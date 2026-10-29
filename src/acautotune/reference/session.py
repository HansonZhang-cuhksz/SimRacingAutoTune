from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..telemetry.live import LiveLaps
from . import channel
from .csp import CarControls, Controls, CspError, PublicState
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

#: How long the program waits for the game to count a lap before it says the
#: car is not driving, in seconds.
#:
#: A session takes a while to begin: the car was first moving 29 seconds
#: after the session started and the game's counter first moved at 115
#: seconds, in the session of 27 October, and at 119 seconds in the one
#: before it. The time is set from those two measurements with room to
#: spare, because a timeout that fires just before the first lap would say
#: the car is not driving when it is.
FIRST_LAP_TIMEOUT_S = 180.0

#: How long the laps may stop coming before the game's window is put back in
#: front, in seconds.
#:
#: The game pauses itself when another window takes the focus, and a paused
#: game counts no laps. A minute is long enough that a slow lap is not
#: mistaken for a pause, and short enough that the stint is saved.
STALL_BEFORE_ASKING_S = 60.0

#: How long the program waits for the session to start again, in seconds.
#:
#: The patch's restart begins a session, and a session takes about half a
#: minute to begin: on 27 October the sessions that followed the restarts
#: were eighteen, twenty-four and forty-nine seconds apart. Two minutes is
#: enough for the new session to have begun, and a restart that was not
#: applied is said so in that time rather than at the end of the round.
SESSION_RESTART_TIMEOUT_S = 120.0

#: How often the program looks at the log the bridge is writing, in seconds.
POLL_INTERVAL_S = 0.5

#: How long the program waits for the in-game app to answer a change of the
#: setup, in seconds.
SETUP_TIMEOUT_S = 10.0


class DriveError(RuntimeError):
    """Raised when the car cannot be driven."""


@dataclass
class DriveReport:
    """What the drive did."""

    laps: list[int] = field(default_factory=list)
    best_ms: int = 0
    connected: bool = False
    stopped: bool = False
    log: Path | None = None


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
    while True:
        state = controls.public_state()
        if state is not None:
            break
        if time.monotonic() > deadline:
            raise DriveError(
                "the game did not start a session: the request for the car has to be "
                "open before the session starts, and the session has to be the one "
                "the game's session file describes"
            )
        time.sleep(0.1)
    report.connected = True

    distance = driver.distance_to_line(state)
    if distance > TRACK_TOLERANCE_M:
        raise DriveError(
            f"the car is {distance:.0f} m from the racing line it should be on, so the "
            "session is not on that track"
        )

    controls.apply(driver.control(state), controls.index)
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
        state = controls.public_state()
        if state is None:
            raise DriveError("the patch stopped publishing the car's state")
        controls.apply(driver.control(state), controls.index)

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

    controls.apply(driver.control(state), controls.index)
    report.best_ms = min(report.laps) if report.laps else 0
    report.stopped = True
    return report


def stop(controls: CarControls) -> None:
    """Let go of the car: the brakes come on and the pedals come up."""
    with contextlib.suppress(CspError):
        # The game may have gone already, and there is nothing left to tell.
        controls.apply(Controls(gas=0.0, brake=1.0))


def _number(text: str | None) -> float | None:
    """A number in the app's answer, or None when it is not one."""
    if text is None:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def ask_for_the_setup_change(
    key: str,
    value: float,
    request: int,
    timeout_s: float = SETUP_TIMEOUT_S,
) -> dict[str, str] | None:
    """Ask the in-game app to change one adjustment of the car's setup.

    The change is asked for in a file the app reads after every simulation
    update, and the app's answer comes back in another file. The request
    carries a number, so the app can tell one request from the next, and the
    answer carries the same number, so the program knows the answer is the
    one it asked for.

    The answer is None when the app did not answer in time, which is a
    different thing from the app saying no.
    """
    channel.write_setup_request(key, value, request)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        answer = channel.read_setup_result()
        if answer is not None:
            done = _number(answer.get("request"))
            if done is not None and done == request:
                return answer
        time.sleep(POLL_INTERVAL_S)
    return None


def wait_for_the_session(
    index: int = 0,
    timeout_s: float = CONNECT_TIMEOUT_S,
    hint: str = "",
) -> PublicState:
    """Wait for the patch to publish the car's state, and give it back.

    The patch publishes the state of every car of a running session, so the
    car can be watched without asking for it. Asking for it is what makes
    the patch swap the car's controller for one the program feeds, and that
    is wanted when the program drives and not wanted when the game does.

    The game waits at its main menu for somebody to press Drive, so a
    session that does not come is usually a game that is waiting. The hint
    says what it is waiting for.
    """
    from .csp import public_state

    deadline = time.monotonic() + timeout_s
    while True:
        state = public_state(index)
        if state is not None:
            return state
        if time.monotonic() > deadline:
            raise DriveError(
                "the game did not start a session: the session has to be the one the "
                "game's own session file describes, and the game has to be running"
                + (f"; {hint}" if hint else "")
            )
        time.sleep(0.1)


def drive_the_laps(
    laps: int,
    telemetry_folder: Path,
    previous_log: Path | None = None,
    timeout_s: float = LAP_TIMEOUT_S,
    poll_s: float = POLL_INTERVAL_S,
    on_stall: object | None = None,
) -> DriveReport:
    """Wait for the game to count the laps, and give their times back.

    The car's own autopilot drives, and the game's own counter says which
    laps count. The bridge writes that counter into the log it writes while
    the session runs, so the laps are read from the log as it grows.

    Each round runs in a session of its own, and the bridge writes a log for
    each session. The log of the round before is named, and the log of this
    round is the one that is not that: a round that counted the laps of the
    round before would measure the car as it was before the change.

    `on_stall` is called once when the laps stop coming, before the wait is
    given up on. It is how the game is brought back to the front: the game
    pauses itself when another window takes the focus, and a paused game
    counts no laps. Measured on this machine: a sweep counted one lap and
    then nothing for three minutes, with nothing wrong in the app's own log.
    """
    report = DriveReport()
    watcher = LiveLaps(telemetry_folder)
    started = time.monotonic()
    deadline = started + timeout_s * max(laps, 1)
    restarted_at: float | None = None
    counted = 0
    last_progress = started
    stalled_once = False

    while True:
        watcher.read()
        if previous_log is not None and watcher.path == previous_log:
            # The session has not started again yet, so the laps in the log
            # are the laps of the round before.
            if restarted_at is None:
                restarted_at = time.monotonic()
            elif time.monotonic() - restarted_at > SESSION_RESTART_TIMEOUT_S:
                raise DriveError(
                    "the session did not start again: the game kept the session it was "
                    "in, so the laps of this round are not there to be counted"
                )
            time.sleep(poll_s)
            continue
        if watcher.count >= laps:
            break
        now = time.monotonic()
        if watcher.count > counted:
            counted = watcher.count
            last_progress = now
        elif now - last_progress > STALL_BEFORE_ASKING_S and not stalled_once:
            # The laps have stopped coming. The likeliest reason is that the
            # game paused itself when another window took the focus, and a
            # paused game counts nothing. The window is put back in front once
            # and the wait carries on; if that was not it, the wait still has
            # its own timeout to reach.
            stalled_once = True
            last_progress = now
            if on_stall is not None:
                on_stall()
        elif now - last_progress > FIRST_LAP_TIMEOUT_S:
            raise DriveError(
                f"the game counted {counted} lap(s) and then nothing for "
                f"{FIRST_LAP_TIMEOUT_S:.0f} seconds; the car is not driving. The game "
                f"pauses itself when another window takes the focus, and a paused game "
                f"counts no laps"
            )
        if now > deadline:
            raise DriveError(
                f"the game counted {counted} of {laps} laps; "
                f"{timeout_s * max(laps, 1):.1f} seconds were allowed"
            )
        time.sleep(poll_s)

    report.laps = watcher.times_ms[-laps:]
    report.best_ms = min(report.laps) if report.laps else 0
    report.connected = True
    report.stopped = True
    report.log = watcher.path
    return report
