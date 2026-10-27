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

#: How far the car may be from the racing line and still be on the track.
#:
#: The patch publishes where the car is on the line, so the line's own
#: point is where the car should be. A car a long way from it is on
#: another track, and driving it here would be driving it into the scenery.
TRACK_TOLERANCE_M = 30.0

#: How much of the lap the car has to cover before the lap is counted.
#:
#: A session can begin with the car part of the way round the lap, so the
#: first crossing of the line is not a lap. The lap is counted when the
#: car has covered all of the lap since the last count.
LAP_FRACTION = 0.95

#: How long the program waits for the patch to take the car over, in seconds.
#:
#: The patch publishes the car's state with a number that changes every time
#: it updates it. The number stands still while the car is not in the
#: program's hands, so it says when the car is being driven.
CAR_TAKEN_TIMEOUT_S = 90.0

#: The speed above which the car counts as moving, in km/h.
#:
#: A session that starts again puts the car back at the line, and the
#: fraction of the lap jumps with it. A lap is only a lap when the car has
#: been moving.
MOVING_KMH = 5.0


class DriveError(RuntimeError):
    """Raised when the car cannot be driven."""


@dataclass
class DriveReport:
    """What the drive did."""

    laps: list[int] = field(default_factory=list)
    best_ms: int = 0
    connected: bool = False
    stopped: bool = False


def _take_the_car(controls: CarControls) -> bool:
    """Ask for the session to start again until the patch has the car.

    The patch takes a car over when the session's cars are set up, so the
    request has to be asked for at the same time as the session starts. The
    patch publishes the car's state with a number that changes every time it
    updates it, and that number stands still while the car is not in the
    program's hands, so the number says when the request has been taken up.

    The request is taken back once the car answers, because the patch reads
    the session control as part of the session's own update: left in place,
    the session starts again and again.
    """
    controls.set_session(restart=True)
    first = controls.state()
    deadline = time.monotonic() + CAR_TAKEN_TIMEOUT_S
    while time.monotonic() < deadline:
        time.sleep(0.1)
        state = controls.state()
        if state is not None and first is not None and state.packet_id != first.packet_id:
            controls.set_session(restart=False)
            return True
    controls.set_session(restart=False)
    return False


def drive(
    controls: CarControls,
    driver: Driver,
    laps: int = 3,
    connect_timeout_s: float = CONNECT_TIMEOUT_S,
    lap_timeout_s: float = LAP_TIMEOUT_S,
    restart_session: bool = False,
) -> DriveReport:
    """Take the car and drive it round the track, lap after lap.

    The controls file is created, which is how the patch is told that a
    program wants to drive this car; the patch then creates the state file
    and from that moment the car is ours. The patch looks for the request
    when the session's cars are set up, so the file has to exist before
    the game starts.
    `restart_session` puts the car back at the start line, which is how a
    later round begins from the same place as the first.
    """
    report = DriveReport()

    deadline = time.monotonic() + connect_timeout_s
    while not controls.attach():
        if time.monotonic() > deadline:
            raise DriveError(
                "the patch did not take the car over: the request for the car has to be "
                "open before the session starts, the patch's custom AI has to be "
                "enabled, and the track has to allow the car to be driven by a program"
            )
        time.sleep(0.1)
    report.connected = True

    state = controls.state()
    if state is None:
        raise DriveError("the patch created the state file but it could not be read")

    distance = driver.distance_to_line(state)
    if distance > TRACK_TOLERANCE_M:
        raise DriveError(
            f"the car is {distance:.0f} m from the racing line it should be on, so the "
            "session is not on that track"
        )

    controls.apply(driver.control(state))
    if restart_session:
        _take_the_car(controls)

    done = 0
    previous = state.spline_position
    travelled = 0.0
    moved = False
    lap_started = time.monotonic()
    last_lap_at: float | None = None

    while done < laps:
        time.sleep(WRITE_INTERVAL_S)
        state = controls.state()
        if state is None:
            raise DriveError("the patch stopped publishing the car's state")
        controls.apply(driver.control(state))

        if state.speed_kmh > MOVING_KMH:
            moved = True

        current = state.spline_position
        if current >= previous:
            travelled += current - previous
        else:
            # The car crossed the line, which is where the fraction of the
            # lap wraps round from one to none.
            travelled += current + 1.0 - previous
        if travelled >= LAP_FRACTION and moved:
            done += 1
            now = time.monotonic()
            if last_lap_at is not None:
                report.laps.append(int((now - last_lap_at) * 1000.0))
            last_lap_at = now
            travelled = 0.0
            moved = False
        previous = current

        if time.monotonic() - lap_started > lap_timeout_s:
            raise DriveError(
                f"the car did not finish a lap in {lap_timeout_s:.0f} seconds; it is "
                f"at {state.speed_kmh:.0f} km/h"
            )

    controls.apply(driver.control(state))
    report.best_ms = min(report.laps) if report.laps else 0
    report.stopped = True
    return report


def stop(controls: CarControls) -> None:
    """Let go of the car: the brakes come on and the pedals come up."""
    with contextlib.suppress(CspError):
        # The game may have gone already, and there is nothing left to tell.
        controls.apply(Controls(gas=0.0, brake=1.0))
