from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..telemetry.live import MOVING_KMH, LiveLaps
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

#: The speed above which the car counts as moving, in km/h, imported from
#: live.py (10.0 km/h) to distinguish driving from suspension settling in pits.

#: How long the program waits for the game to count a lap before it says the
#: car is not driving, in seconds.
#:
#: A session takes a while to begin: the car was first moving 29 seconds
#: after the session started and the game's counter first moved at 115
#: seconds, in the session of 27 October, and at 119 seconds in the one
#: before it. The time is set with room to spare for track loading, pit countdown
#: and out-laps on longer circuits, because a timeout that fires just before
#: the first lap would say the car is not driving when it is.
FIRST_LAP_TIMEOUT_S = 300.0

#: How long the laps may stop coming before the game's window is put back in
#: front, in seconds.
#:
#: The game pauses itself when another window takes the focus, and a paused
#: game counts no laps. A minute is long enough that a slow lap is not
#: mistaken for a pause, and short enough that the stint is saved.
STALL_BEFORE_ASKING_S = 60.0

#: How long the car may stand still before the session is started again, in
#: seconds.
#:
#: Measured on this machine: the game's own driver stopped applying any input
#: seventy-five seconds into a lap, the car coasted to a stop off the track, and
#: the words on the screen were a lap time running on and nothing else. Nothing
#: outside the game can drive a car from where it has stopped, and a session
#: that starts again is the game's own way of putting a car back on the track.
#:
#: It is longer than a pit stop, so a car being serviced is not taken for a car
#: that has stopped, and shorter than the wait for a lap, so a stint is put
#: together again rather than given up on.
CAR_STOPPED_S = 45.0

#: How many times a stint is started again for a car that stops.
#:
#: A car that stops again after the session was started again is a car this
#: program cannot drive on this track, and two attempts say so without spending
#: a whole stint on it.
STOPPED_RESTARTS = 2

#: How long the program waits for the session to start again, in seconds.
#:
#: The patch's restart begins a session, and a session takes about half a
#: minute to begin: on 27 October the sessions that followed the restarts
#: were eighteen, twenty-four and forty-nine seconds apart. Two minutes is
#: enough for the new session to have begun, and a restart that was not
#: applied is said so in that time rather than at the end of the round.
SESSION_RESTART_TIMEOUT_S = 120.0

#: How long to wait before asking the game to start the session again, when
#: the log is still the previous round's. Measured on this machine: a restart
#: asked for once was missed and the run stopped with the round uncounted, so
#: the request is repeated once before the round is given up.
SESSION_RESTART_ASK_AGAIN_S = 20.0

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
    user_stopped: bool = False
    log: Path | None = None
    #: How many times the session was started again because the car stopped.
    #:
    #: A stint that had to be started again measured a different session from
    #: the one it began in, so a reader is told rather than left to work it out
    #: from the log's name.
    restarts: int = 0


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
        channel.keep_driving()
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
        channel.keep_driving()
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


def _why_no_laps_came(
    counted: int,
    laps: int,
    speed: float | None,
    moved: bool,
    restarts: int,
    growing: bool,
) -> str:
    """What the session said about a stint that stopped counting laps.

    A driver reading "the car is not driving" needs the reason, because the
    reasons this machine has produced need different work: a car that never
    moved is a car the app in the game never let out, a log that stopped growing
    is a game that is not simulating, a car that is moving and not counted is
    driving a lap the game does not count, and a car that has stopped is a car
    that nothing is driving.
    """
    doing = "no speed has been read" if speed is None else f"it was doing {speed:.0f} km/h"
    if not growing:
        return (
            f"the game counted {counted} of {laps} laps and then the log the bridge "
            "writes stopped growing, so the game was not simulating. A game pauses "
            "itself when another window takes the focus, and a paused game counts "
            "no laps"
        )
    if not moved:
        return (
            f"the game counted {counted} of {laps} laps and the car has not moved "
            "since the session started. The app in the game presses the game's own "
            "Start button once the car has stood still in its pit box, so a car that "
            "never moves is a car the app was not heard about: check that the app is "
            "installed, and that the word that the program is driving reached it"
        )
    if speed is not None and speed > MOVING_KMH:
        return (
            f"the game counted {counted} of {laps} laps while the car was moving "
            f"({doing}). The game counts a lap when the car crosses the line, so a "
            "car that moves and is not counted is driving a lap the game does not "
            "count"
        )
    if restarts == 1:
        again = " The session was started again once and the car stopped again."
    elif restarts > 1:
        again = (
            f" The session was started again {restarts} times and the car stopped "
            "again."
        )
    else:
        again = ""
    return (
        f"the game counted {counted} of {laps} laps and the car came to a standstill "
        f"({doing}). A car that is not moving cannot be counted." + again
    )


def drive_the_laps(
    laps: int,
    telemetry_folder: Path,
    previous_log: Path | None = None,
    timeout_s: float = LAP_TIMEOUT_S,
    poll_s: float = POLL_INTERVAL_S,
    on_stall: object | None = None,
    restart: object | None = None,
    restart_expected: bool = True,
    on_menu: object | None = None,
    on_lap: object | None = None,
    should_stop: object | None = None,
) -> DriveReport:
    """Wait for the game to count the laps, and give their times back.

    The car's own autopilot drives, and the game's own counter says which
    laps count. The bridge writes that counter into the log it writes while
    the session runs, so the laps are read from the log as it grows.

    Each round runs in a session of its own, and the bridge writes a log for
    each session. The log of the round before is named, and the log of this
    round is the one that is not that: a round that counted the laps of the
    round before would measure the car as it was before the change.

    A stint that continues the session instead of starting a new one says so
    with `restart_expected=False`: the laps it counts are the ones the car
    drove from the moment it began, in whichever log the session is writing.

    The car is watched as well as the counter, because the two failures look
    the same from the counter alone and need different work. A log that has
    stopped growing is a game that is not simulating, which is what a pause
    looks like, and the window is put back in front. A car that has stopped,
    with the log still growing, is a car nothing is driving: `restart` is the
    game's own way of putting it back on the track, and it is called for that.
    The word that the program is driving is kept fresh while this waits, so
    the app in the game does not take this program for one that has gone.
    """
    report = DriveReport()
    watcher = LiveLaps(telemetry_folder, previous_log=previous_log)
    started = time.monotonic()
    deadline = started + timeout_s * max(laps, 1)
    restarted_at: float | None = None
    counted = 0
    last_progress = started
    stalled_once = False
    session = watcher.path
    rows_seen = 0
    rows_at = started
    moved = False
    moved_at = started
    asked_again = False
    menu_attempts = 0
    last_menu_at = started

    while True:
        if callable(should_stop) and should_stop():
            report.laps = watcher.lap_times_ms[-laps:] if watcher.lap_times_ms else []
            report.best_ms = min(report.laps) if report.laps else 0
            report.connected = True
            report.stopped = True
            report.user_stopped = True
            report.log = watcher.path
            channel.write_drive(False)
            return report
        watcher.read()
        channel.keep_driving()
        if restart_expected and previous_log is not None and watcher.path == previous_log:
            # The session has not started again yet, so the laps in the log
            # are the laps of the round before.
            if restarted_at is None:
                restarted_at = time.monotonic()
            elif time.monotonic() - restarted_at > SESSION_RESTART_TIMEOUT_S:
                raise DriveError(
                    "the session did not start again: the game kept the session it was "
                    "in, so the laps of this round are not there to be counted"
                )
            elif (
                restart is not None
                and report.restarts < STOPPED_RESTARTS
                and time.monotonic() - restarted_at > SESSION_RESTART_ASK_AGAIN_S
                and not asked_again
            ):
                # Measured on this machine: a restart asked for once was not
                # taken, and the run stopped with every lap of the round
                # uncounted. The request is a one-shot flag and the game can
                # miss it while it is busy, so it is asked for again before
                # the round is given up — once, after the first attempt has
                # had time to land.
                asked_again = True
                report.restarts += 1
                restart()
            time.sleep(poll_s)
            continue
        if watcher.laps >= laps:
            break

        now = time.monotonic()
        if watcher.path != session:
            # A session that starts again puts the car back in its pit box, so
            # what the car did in the session before says nothing about this
            # one: the laps and the movement both begin again.
            session = watcher.path
            counted = 0
            moved = False
            rows_seen = 0
            rows_at = now
            moved_at = now
            menu_attempts = 0
            last_menu_at = now
        if watcher.rows != rows_seen:
            rows_seen = watcher.rows
            rows_at = now
            stalled_once = False
        if watcher.moved or (
            watcher.speed_kmh is not None and watcher.speed_kmh > MOVING_KMH
        ):
            moved = True
        if watcher.speed_kmh is not None and watcher.speed_kmh > MOVING_KMH:
            moved_at = now
        if watcher.laps > counted:
            counted = watcher.laps
            last_progress = now
            if callable(on_lap):
                try:
                    on_lap(counted, laps, watcher.count)
                except Exception:
                    pass

        if (
            not moved
            or (
                counted == 0
                and (
                    watcher.speed_kmh is None
                    or watcher.speed_kmh <= MOVING_KMH
                )
            )
        ) and on_menu is not None:
            # If the car has not moved after 3 seconds, or if 6 seconds have
            # passed since the last menu press, drive the menu up to 4 times.
            if (
                now - started > 3.0
                and menu_attempts < 4
                and (menu_attempts == 0 or now - last_menu_at > 6.0)
            ):
                menu_attempts += 1
                last_menu_at = now
                try:
                    on_menu()
                except Exception:
                    pass

        if (
            moved
            and now - moved_at > CAR_STOPPED_S
            and now - rows_at < STALL_BEFORE_ASKING_S
        ):
            # The car was being driven and has stopped, with the log still
            # growing. Nothing outside the game can drive it from where it is,
            # and a session that starts again is the game's own way of putting
            # a car back on the track.
            if restart is None or report.restarts >= STOPPED_RESTARTS:
                raise DriveError(
                    _why_no_laps_came(
                        counted,
                        laps,
                        watcher.speed_kmh,
                        moved,
                        report.restarts,
                        now - rows_at < STALL_BEFORE_ASKING_S,
                    )
                )
            report.restarts += 1
            moved = False
            moved_at = now
            rows_at = now
            last_progress = now
            menu_attempts = 0
            last_menu_at = now
            restart()
        elif now - rows_at > STALL_BEFORE_ASKING_S and not stalled_once:
            # The log is not growing, so the game is not simulating. The
            # likeliest reason is that it paused itself when another window
            # took the focus, and a paused game counts nothing. The window is
            # put back in front once and the wait carries on.
            stalled_once = True
            if on_stall is not None:
                on_stall()
        timeout_limit = FIRST_LAP_TIMEOUT_S if counted == 0 else timeout_s
        if now - last_progress > timeout_limit:
            raise DriveError(
                _why_no_laps_came(
                    counted,
                    laps,
                    watcher.speed_kmh,
                    moved,
                    report.restarts,
                    now - rows_at <= STALL_BEFORE_ASKING_S,
                )
            )
        if now > deadline:
            raise DriveError(
                f"the game counted {counted} of {laps} laps; "
                f"{timeout_s * max(laps, 1):.1f} seconds were allowed"
            )
        time.sleep(poll_s)

    report.laps = watcher.lap_times_ms[-laps:]
    report.best_ms = min(report.laps) if report.laps else 0
    report.connected = True
    report.stopped = True
    report.log = watcher.path
    return report
