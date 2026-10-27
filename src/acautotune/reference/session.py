from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field

from .csp import CarControls, Controls, CspError
from .driver import Driver

#: How often the controls are written, in seconds.
#:
#: The patch reads them at 333 Hz, and the game runs its physics faster
#: than that; writing them a hundred times a second is more than enough
#: and leaves the program idle.
WRITE_INTERVAL_S = 0.01

#: How long the program waits for the patch to take the car over, in seconds.
CONNECT_TIMEOUT_S = 30.0

#: How long a lap may take before the program gives up on it, in seconds.
LAP_TIMEOUT_S = 300.0


class DriveError(RuntimeError):
    """Raised when the car cannot be driven."""


@dataclass
class DriveReport:
    """What the drive did."""

    laps: list[int] = field(default_factory=list)
    best_ms: int = 0
    connected: bool = False
    stopped: bool = False


def _laps_done(previous: float, current: float) -> bool:
    """Whether the car has crossed the line since the last sample.

    The patch publishes where the car is on the track as a fraction of the
    lap, and crossing the line is where that fraction wraps.
    """
    if previous < 0.0 or current < 0.0:
        return False
    return current < previous - 0.5


def drive(
    controls: CarControls,
    driver: Driver,
    laps: int = 3,
    connect_timeout_s: float = CONNECT_TIMEOUT_S,
    lap_timeout_s: float = LAP_TIMEOUT_S,
) -> DriveReport:
    """Take the car and drive it round the track, lap after lap.

    The controls file is created, which is how the patch is told that a
    program wants to drive this car; the patch then creates the state file
    and from that moment the car is ours.
    """
    report = DriveReport()

    deadline = time.monotonic() + connect_timeout_s
    while not controls.attach():
        if time.monotonic() > deadline:
            raise DriveError(
                "the patch did not take the car over: check that the patch's custom AI is "
                "enabled, that the track's surfaces.ini allows it, and that the car is "
                "on the track"
            )
        time.sleep(0.1)
    report.connected = True

    state = controls.state()
    if state is None:
        raise DriveError("the patch created the state file but it could not be read")

    controls.apply(driver.control(state))
    controls.set_session(restart=True)

    done = 0
    previous = state.spline_position
    lap_started = time.monotonic()

    while done < laps:
        time.sleep(WRITE_INTERVAL_S)
        state = controls.state()
        if state is None:
            raise DriveError("the patch stopped publishing the car's state")
        controls.apply(driver.control(state))

        if _laps_done(previous, state.spline_position):
            done += 1
            report.laps.append(state.lap_time_ms)
            lap_started = time.monotonic()
        previous = state.spline_position

        if time.monotonic() - lap_started > lap_timeout_s:
            raise DriveError(
                f"the car did not finish a lap in {lap_timeout_s:.0f} seconds; it is "
                f"at {state.speed_kmh:.0f} km/h"
            )

    controls.apply(driver.control(state))
    report.best_ms = max(report.laps) if report.laps else 0
    report.stopped = True
    return report


def stop(controls: CarControls) -> None:
    """Let go of the car: the brakes come on and the pedals come up."""
    with contextlib.suppress(CspError):
        # The game may have gone already, and there is nothing left to tell.
        controls.apply(Controls(gas=0.0, brake=1.0))
