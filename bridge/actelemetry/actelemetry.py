"""AC Telemetry -- an Assetto Corsa app that logs the car's state to a file.

This runs INSIDE Assetto Corsa, on the game's own embedded interpreter, which
is Python 3.3. So: no f-strings, no type annotations, no dataclasses, no
pathlib. Keep it that way, or the game will refuse to load the app.

What it does
------------

Every sample tick it reads the state channels the game publishes and appends
one row to a CSV. The file is the input to the diagnosis layer, which needs
the channels that describe how the car is behaving rather than how fast it is
going: the slip angles and wheel loads that say which axle is saturating, the
ride height and wheel loads that say whether the car is bottoming out, the
inner/middle/outer tyre temperatures that say whether the contact patch is
working evenly.

The channel list is not a guess. `acsys.CS` is read from the game's own
constants, and the shape of each channel is discovered at run time: some
channels return all four wheels at once, some need a wheel index, some return
a single number. The app works out which is which before it writes the header,
so a channel that behaves differently in a different car does not break the
file.

Installing it
-------------

Copy the `actelemetry` folder into the game's `apps/python` folder and add
this to `Documents/Assetto Corsa/cfg/python.ini`:

    [ACTELEMETRY]
    ACTIVE=1

Content Manager will install a zipped copy of the folder for you, which is
the easier route. The app writes only to the output folder named in
`config.ini`; it does not write anywhere in the game.
"""

import os
import sys
import time
import traceback

import ac
import acsys

#: The version of this build.
#:
#: The tool reads this out of the copy installed in the game and compares it
#: with the copy it was written against, so that a stale build in the game
#: is noticed instead of being discovered from a mislabelled log. Keep it
#: in step with the package the build script ships.
#:
#: 0.6.0 writes whose car the session was and which track it was on. A log
#: without them can be read against any car's own files, and every number
#: taken from it would then be wrong without anything saying so.
#:
#: 0.7.0 writes a name only when the game answers with one. Measured on a
#: log from 0.6.0: the car answered with its own name and the track answered
#: with the number -1, so the sidecar said the session was driven on a track
#: called -1. A number is not a name, and a file whose whole purpose is to
#: say whose session it was must not contain one.
#:
#: 0.8.0 does not write a frame the game has already handed over. Measured on
#: a real log: 16621 of its 21425 rows were the same frame as the row before,
#: in one run of 16551, because the game was paused and the channels went on
#: answering with the last frame. Three quarters of that session was nothing,
#: and every share taken over its samples was three parts nothing.
#:
#: 0.9.0 writes the laps of a session that has been restarted into a file of
#: their own. Measured on this machine: the game's lap counter went back to
#: zero when the session was restarted, and the laps that followed went into
#: the file of the session before, so the tool could not tell the two rounds
#: apart and said the session had not started again.
#:
#: 0.10.0 passes on whether the program is still driving the car. The Lua app
#: hands the car to the game's autopilot and only the game can take it back,
#: so a stint that ended left the car lapping: measured on this machine, past
#: a hundred and six laps after the program had finished with it.
VERSION = "0.12.0"

CONFIG_FILE = "config.ini"
DEFAULT_OUTPUT_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "ACAutoTune",
    "telemetry",
)
DEFAULT_SAMPLE_HZ = 50.0

# label -> (acsys attribute name, kind)
#
# Three kinds, and they are not interchangeable:
#
# "car"       one reading for the whole car, possibly a tuple of parts
#              (the accelerations, the ride heights)
# "wheels"    the game returns the four corners in one tuple, whatever
#              wheel you name: load, camber, slip angle, pressure, core
#              temperature, loaded radius, yaw moment
#
# "per_wheel" the wheel you name selects that corner, and the reading is a
#              tuple of parts for it: the tyre temperatures come back as
#              inner, middle and outer
#
# Getting this wrong is how a file ends up with the front left written
# four times, or with four corners named when there is one.
#
# The tuple of a "wheels" channel is in the game's own wheel order: front
# left, front right, rear left, rear right. The axle split has been
# checked against the car's own camber ranges and the load transfer; see
# docs/decisions/ADR-0003.
CHANNELS = [
    ("speed_kmh", "SpeedKMH", "car"),
    ("speed_ms", "SpeedMS", "car"),
    ("gas", "Gas", "car"),
    ("brake", "Brake", "car"),
    ("clutch", "Clutch", "car"),
    ("steer", "Steer", "car"),
    ("gear", "Gear", "car"),
    ("rpm", "RPM", "car"),
    ("acc_g", "AccG", "car"),
    ("mz", "Mz", "wheels"),
    ("local_velocity", "LocalVelocity", "car"),
    ("local_angular_velocity", "LocalAngularVelocity", "car"),
    ("spline_position", "NormalizedSplinePosition", "car"),
    ("slip_angle", "SlipAngle", "wheels"),
    ("slip_angle_patch", "SlipAngleContactPatch", "wheels"),
    ("slip_ratio", "SlipRatio", "wheels"),
    ("tyre_slip", "TyreSlip", "wheels"),
    ("load", "Load", "wheels"),
    ("camber_deg", "CamberDeg", "wheels"),
    ("toe_in_deg", "ToeInDeg", "per_wheel"),
    ("dynamic_pressure", "DynamicPressure", "wheels"),
    ("core_temp_c", "CurrentTyresCoreTemp", "wheels"),
    ("tyre_temp", "LastTyresTemp", "per_wheel"),
    ("loaded_radius", "TyreLoadedRadius", "wheels"),
    ("ride_height_m", "RideHeight", "car"),
    ("aero_cd", "Aero", "aero"),
    ("aero_cl_front", "Aero", "aero_front"),
    ("aero_cl_rear", "Aero", "aero_rear"),
    ("lap_count", "LapCount", "car"),
    ("lap_time_ms", "LapTime", "car"),
    ("last_lap_ms", "LastLap", "car"),
    ("best_lap_ms", "BestLap", "car"),
    ("lap_invalidated", "LapInvalidated", "car"),
    ("drs_enabled", "DrsEnabled", "car"),
    ("kers_charge", "KersCharge", "car"),
    ("engine_limiter", "IsEngineLimiterOn", "car"),
    ("turbo_boost", "TurboBoost", "car"),
    ("tyre_dirty", "TyreDirtyLevel", "wheels"),
    ("surface_def", "TyreSurfaceDef", "car"),
]

WHEEL_NAMES = ["FL", "FR", "RL", "RR"]

#: The file a program writes the car's controls into.
#:
#: It sits beside the logs this app writes, because that is the one folder
#: both sides already agree on. The patch's own shared memory file would
#: carry them as well, but the patch does not hand the car over on this
#: machine, and the game's Python has no ctypes to read a shared memory
#: file with.
CHANNEL_FILE = "controls.txt"

#: The controls that are passed on, and the key each is stored under.
#:
#: The keys are the patch's shared storage between its Lua and its Python
#: sides.
RELAYED = (
    ("gas", "acautotune.gas"),
    ("brake", "acautotune.brake"),
    ("clutch", "acautotune.clutch"),
    ("steer", "acautotune.steer"),
    ("handbrake", "acautotune.handbrake"),
)

#: The file a program asks for a change of the car's setup in.
#:
#: It sits beside the controls, for the same reason: it is the one folder
#: the program, this app and the patch's own Lua app already agree on.
SETUP_FILE = "setup.txt"

#: The file this app writes what the Lua app made of that change into.
SETUP_RESULT_FILE = "setup-result.txt"

#: The keys a setup change is passed on under.
SETUP_KEYS = (
    ("key", "acautotune.setup.key"),
    ("value", "acautotune.setup.value"),
    ("request", "acautotune.setup.request"),
)

#: The keys the Lua app's answer comes back under.
SETUP_RESULT_KEYS = (
    ("request", "acautotune.setup.done"),
    ("result", "acautotune.setup.result"),
    ("value", "acautotune.setup.applied"),
)

#: The key the app publishes the car's current setup under.
#:
#: The file the game keeps is not always what the car is running: the program
#: changes the setup in the running session, and the game writes the file only
#: when the session ends. Measured on this machine: the file said the front toe
#: was at five while the car was running with it at two.
SETUP_CURRENT_KEY = "acautotune.setup.current"

#: The file the app's current setup is written into.
SETUP_CURRENT_FILE = "setup-current.txt"

#: The file that says whether the program is driving the car at all.
#:
#: The Lua app hands the car to the game's autopilot and nothing hands it
#: back, so a stint that ends leaves the car lapping for as long as the game
#: is open. Measured on this machine: a stint the program had finished went
#: on to a hundred and six laps. The program says here whether it is still
#: driving, and the app parks the car when it is not.
DRIVE_FILE = "drive.txt"

#: The key the answer to that question is passed on under.
DRIVE_KEY = "acautotune.drive.active"

#: The key the time of that answer is passed on under.
#:
#: A value on its own cannot say whether the program is still there: the patch
#: keeps whatever was written last, so an app that reloads mid-stint reads the
#: "not driving" of the run before and parks a car that is being driven.
DRIVE_WRITTEN_KEY = "acautotune.drive.written_at"

#: The patch's own functions, which the game does not publish.
#:
#: The patch adds about two hundred functions to the game's own API, and
#: the ones that matter here are the channels the game has no name for:
#: the damper's travel and force, the bump stop's movement, the spring's
#: force, the suspension's travel, the toe, the brake disc's temperature,
#: the tyre's carcass temperature and its inner, middle and outer surface
#: temperatures, the aerodynamic roll, and whether the car is running the
#: extended physics at all.
#:
#: They do not all take the same arguments. Some want the corner alone,
#: some want the car and the corner, and some want the car alone. The call
#: that answers is found at run time, in the same way the shape of a
#: channel is found at run time, and the answer is kept for the session.
EXT_CHANNELS = [
    ("damper_travel", "ext_getDamperTravel", "wheel"),
    ("damper_force", "ext_getDamperForce", "wheel"),
    ("bumpstop", "ext_getBumpstopDisp", "wheel"),
    ("spring_force", "ext_getSpringForce", "wheel"),
    ("suspension_travel", "ext_getSuspensionTravel", "wheel"),
    ("toe", "ext_getToe", "wheel"),
    ("brake_core_temp", "ext_getBrakeCoreTemp", "wheel"),
    ("tyre_carcass_temp", "ext_getTyreCarcassTemp", "wheel"),
    ("tyre_temp_inner", "ext_getTyreTempI", "wheel"),
    ("tyre_temp_middle", "ext_getTyreTempM", "wheel"),
    ("tyre_temp_outer", "ext_getTyreTempO", "wheel"),
    ("aero_roll", "ext_getAeroRoll", "car"),
    ("aero_speed", "ext_getAeroSpeed", "car"),
    ("downforce", "ext_getDownforce", "car"),
    ("drag", "ext_getDrag", "car"),
    ("extended_physics", "ext_isExtendedPhysics", "car"),
]

_state = {
    "handle": None,
    "columns": [],
    "shapes": {},
    "channels": [],
    "last_sample": 0.0,
    "started": 0.0,
    "rows": 0,
    # The frame written last, so a game that is paused and keeps handing back
    # the same frame does not fill the log with it, and how many such frames
    # have been passed over.
    "last_row": None,
    "repeated": 0,
}


def _read_config():
    """Read config.ini from beside this file. Missing file means defaults."""
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, CONFIG_FILE)
    values = {"output_dir": DEFAULT_OUTPUT_DIR, "sample_hz": DEFAULT_SAMPLE_HZ}
    if not os.path.isfile(path):
        return values
    try:
        handle = open(path)
    except OSError:
        return values
    try:
        for line in handle:
            line = line.split(";")[0].split("#")[0].strip()
            if not line or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip().lower()
            value = value.strip()
            if key == "output_dir" and value:
                values["output_dir"] = value
            elif key == "sample_hz":
                try:
                    values["sample_hz"] = max(1.0, float(value))
                except ValueError:
                    pass
    finally:
        handle.close()
    return values


def _get_state(channel):
    """Read one channel, returning None when the game refuses it."""
    try:
        return ac.getCarState(0, channel)
    except Exception:
        return None


def _channel_of(name):
    """The acsys constant for a channel name, or None when it does not exist."""
    return getattr(acsys.CS, name, None)


def _parts(value):
    """A reading as a list of parts, whatever shape the game returned."""
    if value is None:
        return []
    if isinstance(value, (tuple, list)):
        return list(value)
    return [value]


def _read_wheel(channel, index):
    """One corner's reading, as a list of parts."""
    try:
        value = ac.getCarState(0, channel, index)
    except Exception:
        return []
    return _parts(value)


def _read_car(channel, selector=None):
    """A car-level reading, as a list of parts."""
    try:
        if selector is None:
            value = ac.getCarState(0, channel)
        else:
            value = ac.getCarState(0, channel, selector)
    except Exception:
        return []
    return _parts(value)


def _call_patch(function, template, index):
    """One reading from one of the patch's own functions."""
    if template == "none":
        return function()
    if template == "car":
        return function(0)
    if template == "corner":
        return function(index)
    if template == "car_corner":
        return function(0, index)
    return None


def _discover(function, kind):
    """How the patch's function wants to be called, and what it answers.

    The call that answers is the one kept, and the plan says which call it
    was, so the reader and the header always agree.
    """
    templates = ["car_corner", "corner"] if kind == "wheel" else ["none", "car"]
    for template in templates:
        try:
            value = _call_patch(function, template, 0)
        except Exception:
            continue
        if value is None:
            continue
        return template, len(_parts(value))
    return None, 0


def _aero_selector(kind):
    return {
        "aero": acsys.AERO.CD,
        "aero_front": acsys.AERO.CL_Front,
        "aero_rear": acsys.AERO.CL_Rear,
    }[kind]


def _relay_controls():
    """Pass the controls a program asked for on to the patch's Lua app.

    The patch's custom-AI interface is the channel a program writes the
    car's controls into. The patch does not hand the car over on this
    machine, so the controls are read from the file the program writes and
    put into the patch's shared storage, where its own Lua app picks them
    up and applies them to the car.
    """
    store = getattr(ac, "ext_storeLua", None)
    if store is None:
        return
    path = os.path.join(_state["config"]["output_dir"], CHANNEL_FILE)
    try:
        handle = open(path)
    except OSError:
        return
    try:
        text = handle.read()
    except OSError:
        return
    finally:
        handle.close()
    parts = text.split()
    if len(parts) < len(RELAYED):
        return
    try:
        values = [float(part) for part in parts[: len(RELAYED)]]
    except ValueError:
        return
    for index, (_name, key) in enumerate(RELAYED):
        try:
            store(key, values[index])
        except Exception:
            return


def _read_pairs(path):
    """The key=value lines of a file, as a dictionary."""
    try:
        handle = open(path)
    except OSError:
        return {}
    try:
        text = handle.read()
    except OSError:
        return {}
    finally:
        handle.close()
    values = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        name, _, value = line.partition("=")
        values[name.strip()] = value.strip()
    return values


def _relay_drive():
    """Pass on whether the program is driving the car.

    The Lua app hands the car to the game's autopilot at the start of a
    session and has no way of its own to know that the program has finished
    with it. This is how it finds out, and a car handed back is a car that
    stops lapping.
    """
    store = getattr(ac, "ext_storeLua", None)
    if store is None:
        return
    path = os.path.join(_state["config"]["output_dir"], DRIVE_FILE)
    values = _read_pairs(path)
    if "active" not in values:
        return
    try:
        store(DRIVE_KEY, values["active"])
        if "written_at" in values:
            store(DRIVE_WRITTEN_KEY, values["written_at"])
    except Exception:
        return


def _relay_the_current_setup(folder, load):
    """Write the setup the car is running into a file the program reads.

    The app publishes it as one block of `name=value` lines, and it is
    written out only when it has changed, because the app publishes it only
    when it has changed.

    The car's name is written with it, because the published setup is the one
    car that is running: the program is asked about a car by name, and a
    setup published for another car says nothing about this one.
    """
    try:
        current = load(SETUP_CURRENT_KEY)
    except Exception:
        return
    if current is None:
        return
    text = str(current)
    if not text.strip():
        return
    if text == _state.get("setup_current"):
        return
    _state["setup_current"] = text
    try:
        handle = open(os.path.join(folder, SETUP_CURRENT_FILE), "w")
    except OSError:
        return
    try:
        handle.write("car={0}\n".format(_car_name()))
        handle.write(text)
        if not text.endswith("\n"):
            handle.write("\n")
    finally:
        handle.close()


def _relay_setup():
    """Pass a change of the car's setup on, and bring the answer back.

    The change a program asks for is read from the file it writes and put
    into the patch's shared storage, where the patch's own Lua app picks it
    up and applies it through the game's setup API. The answer comes back
    the same way and is written into a file the program reads.

    The car's current setup comes back the same way. The app publishes it, and
    it is written into a file of its own, so the program can prescribe against
    what the car is actually running rather than against a file the game has
    not written yet.
    """
    store = getattr(ac, "ext_storeLua", None)
    load = getattr(ac, "ext_loadLua", None)
    if store is None:
        return
    folder = _state["config"]["output_dir"]

    asked = _read_pairs(os.path.join(folder, SETUP_FILE))
    for name, key in SETUP_KEYS:
        if name not in asked:
            continue
        try:
            store(key, asked[name])
        except Exception:
            return

    if load is None:
        return
    _relay_the_current_setup(folder, load)
    answer = {}
    for name, key in SETUP_RESULT_KEYS:
        try:
            value = load(key)
        except Exception:
            continue
        if value is None:
            continue
        answer[name] = str(value)
    if not answer:
        return
    if answer == _state.get("setup_answer"):
        return
    _state["setup_answer"] = answer
    try:
        handle = open(os.path.join(folder, SETUP_RESULT_FILE), "w")
    except OSError:
        return
    try:
        for name in sorted(answer):
            handle.write("{}={}\n".format(name, answer[name]))
    finally:
        handle.close()


def _build_plan():
    """Decide, once, what every channel contributes to a row.

    The plan is fixed when the log opens and the writer obeys it for the
    whole session, so the header and the rows can never disagree. A
    channel that changes its shape mid-session -- one that answers with a
    tuple when the car is loaded and a single number in the garage -- is
    padded or trimmed to the shape it had at the start.
    """
    plan = []
    for label, attribute, kind in CHANNELS:
        channel = _channel_of(attribute)
        if channel is None:
            continue
        if kind == "per_wheel":
            counts = [len(_read_wheel(channel, index)) for index in range(4)]
            count = max(counts) if counts else 0
        elif kind == "wheels":
            count = len(_read_car(channel))
        elif kind in ("aero", "aero_front", "aero_rear"):
            count = len(_read_car(channel, _aero_selector(kind)))
        else:
            count = len(_read_car(channel))
        if count <= 0:
            continue
        plan.append((label, channel, kind, count, None))
    for label, name, kind in EXT_CHANNELS:
        function = getattr(ac, name, None)
        if function is None:
            continue
        template, count = _discover(function, kind)
        if count <= 0:
            continue
        plan.append((label, function, kind, count, template))
    return plan


def _build_columns(plan):
    """The column names, in the order the plan writes them."""
    columns = []
    for label, _reader, kind, count, _template in plan:
        if kind == "per_wheel":
            for wheel_name in WHEEL_NAMES:
                for part in range(count):
                    if count == 1:
                        columns.append("{0}_{1}".format(label, wheel_name))
                    else:
                        columns.append("{0}_{1}_{2}".format(label, wheel_name, part))
        elif kind == "wheels":
            for index in range(count):
                if count == 4:
                    columns.append("{0}_{1}".format(label, WHEEL_NAMES[index]))
                else:
                    columns.append("{0}_{1}".format(label, index))
        elif kind == "wheel":
            for wheel_name in WHEEL_NAMES:
                for part in range(count):
                    if count == 1:
                        columns.append("{0}_{1}".format(label, wheel_name))
                    else:
                        columns.append("{0}_{1}_{2}".format(label, wheel_name, part))
        else:
            for index in range(count):
                if count == 1:
                    columns.append(label)
                else:
                    columns.append("{0}_{1}".format(label, index))
    return columns


def _read_values(plan):
    """Read every channel for this tick and flatten it to a row of strings."""
    row = []
    for _label, reader, kind, count, template in plan:
        if template is None:
            if kind == "per_wheel":
                for index in range(4):
                    parts = _read_wheel(reader, index)
                    row.extend(_format(parts, count))
            elif kind == "wheels":
                row.extend(_format(_read_car(reader), count))
            elif kind in ("aero", "aero_front", "aero_rear"):
                row.extend(_format(_read_car(reader, _aero_selector(kind)), count))
            else:
                row.extend(_format(_read_car(reader), count))
        elif kind == "wheel":
            for index in range(4):
                try:
                    value = _call_patch(reader, template, index)
                except Exception:
                    value = None
                row.extend(_format(_parts(value), count))
        else:
            try:
                value = _call_patch(reader, template, 0)
            except Exception:
                value = None
            row.extend(_format(_parts(value), count))
    return row


def _format(parts, count):
    """Exactly `count` values, so the row is always the width of the header."""
    values = []
    for index in range(count):
        if index < len(parts) and parts[index] is not None:
            values.append("{0:.4f}".format(float(parts[index])))
        else:
            values.append("")
    return values


def _row_index(plan, label):
    """Where a channel's first value falls in a row.

    The plan is the order the channels are read in and the row is the order
    they are written in, and they are the same order, so the place of a
    channel in the row is the sum of the widths of the channels before it.
    """
    offset = 0
    for entry_label, _reader, kind, count, _template in plan:
        if entry_label == label:
            return offset
        if kind in ("per_wheel", "wheel"):
            offset += 4 * count
        else:
            offset += count
    return None


def _the_session_started_again(row):
    """Whether the game has begun a session again.

    The game's own lap counter goes back to zero when a session starts again,
    and that is the signal: a car that was on lap seven of a session and is
    suddenly on lap zero is in a new session.

    Measured on this machine: a round's laps were written into the file of
    the round before, because the bridge kept writing into the file it had
    opened when the car first appeared and never noticed that the session had
    been replaced. The tool could not tell the two rounds apart, and said the
    session had not started again.

    The counter is the signal and not the file: a session that is restarted
    before the car has completed a lap has no counter to go down, and the
    laps of that session are not there to be counted anyway.
    """
    index = _state.get("lap_index")
    if index is None or index >= len(row):
        return False
    try:
        laps = float(row[index])
    except ValueError:
        return False
    last = _state.get("last_laps")
    _state["last_laps"] = laps
    if last is None:
        return False
    return laps < last - 0.5


def _open_log(config):
    """Open the log file and write its header."""
    folder = config["output_dir"]
    if not os.path.isdir(folder):
        try:
            os.makedirs(folder)
        except OSError:
            folder = DEFAULT_OUTPUT_DIR
            config["output_dir"] = folder
            if not os.path.isdir(folder):
                try:
                    os.makedirs(folder)
                except OSError:
                    return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(folder, "ac-{0}.csv".format(stamp))
    # A session that starts again in the same second as the one before it
    # would take the same name, and the laps of the session before would be
    # overwritten by the laps of this one. The name is made unique instead.
    attempt = 0
    while os.path.exists(path):
        attempt += 1
        path = os.path.join(
            folder, "ac-{0}-{1}.csv".format(stamp, attempt)
        )
    try:
        handle = open(path, "w")
    except OSError:
        return None
    _state["path"] = path

    plan = _build_plan()
    columns = _build_columns(plan)
    _state["plan"] = plan
    _state["lap_index"] = _row_index(plan, "lap_count")
    handle.write("time_s,")
    handle.write(",".join(columns))
    handle.write("\n")
    # The header is flushed on its own. A session that ends before the
    # first flush used to leave an empty file behind, and an empty file
    # looks exactly like a session that never happened.
    handle.flush()

    _state["handle"] = handle
    _state["columns"] = columns
    _state["started"] = time.time()
    # A new session starts with nothing remembered, so its first frame is
    # always written even when it is the same as the last frame of the
    # session before it.
    _state["last_row"] = None
    _state["repeated"] = 0
    _write_meta(path, columns, False, 0)
    return handle


def _write_meta(path, columns, ok, errors):
    """Write the session's metadata beside the data.

    It records facts only. Whether a corner channel really holds four
    corners of data is a question about the values, and the values are
    only worth looking at once the car has moved, so the analysis layer
    answers it from the session itself.

    It also records whether the bridge managed to write a row. A log with
    a header and no rows is indistinguishable from a session that never
    happened, so the bridge says which one it was, in the file the tool
    already reads.

    It records whose car the session was and which track it was on. A log
    with no car in it can be read against any car's own files -- its mass,
    its tyres, its setup -- and every one of those numbers would then be
    wrong without anything saying so. The game knows both, so the bridge
    asks and writes them down.
    """
    try:
        handle = open(path[:-4] + ".meta", "w")
        handle.write("min_height_m={0}\n".format(_min_height()))
        handle.write("sample_hz={0}\n".format(_state["config"]["sample_hz"]))
        handle.write("columns={0}\n".format(len(columns)))
        handle.write("bridge_version={0}\n".format(VERSION))
        handle.write("bridge_ok={0}\n".format(1 if ok else 0))
        handle.write("errors={0}\n".format(errors))
        handle.write("repeated_rows={0}\n".format(_state.get("repeated", 0)))
        handle.write("car_name={0}\n".format(_car_name()))
        handle.write("track_name={0}\n".format(_track_name()))
        handle.close()
    except (OSError, KeyError):
        pass


def _car_name():
    """The name the game gives the car this session was in."""
    return _a_name("car_name", lambda: ac.getCarName(0))


def _track_name():
    """The name the game gives the track this session was on."""
    return _a_name("track_name", lambda: ac.getTrackName())


def _a_name(key, ask):
    """A name the game gives, or nothing, and never a number.

    The game answers these two questions while a session is loaded, and
    answers something else outside one. Measured on this build: the track
    answers with the number -1, which is not a name, while the car answers
    with its own name at the same moment.

    So the answer is only taken when it is a name, and the first name is kept
    and written on every later write of the file. A log that says its track
    was -1 is a log that says something untrue and reads as if it were
    measured; a log that says nothing is silent, which the tool already knows
    how to say.
    """
    known = _state.get(key)
    if known:
        return known
    try:
        answer = ask()
    except Exception:
        return ""
    if not isinstance(answer, str) or not answer:
        return ""
    _state[key] = answer
    return answer


def _note_ok():
    """Record, once, that the bridge wrote a row."""
    if _state.get("ok"):
        return
    _state["ok"] = True
    _write_meta(_state.get("path"), _state.get("columns", []), True,
                _state.get("errors", 0))


def _note_error(where, info):
    """Record a failure beside the log, and keep the session alive.

    The bridge used to let an exception out of `acUpdate`, and the game
    swallowed it without a word. The result was a log with a header and
    no rows, which looks exactly like a session that never happened, and
    which cost a whole stint to discover. Now the failure is written next
    to the session, and the next tick tries again.
    """
    _state["errors"] = _state.get("errors", 0) + 1
    path = _state.get("path")
    if not path:
        return
    try:
        handle = open(path[:-4] + ".err", "a")
        handle.write("{0}: {1}\n".format(
            where, "".join(traceback.format_exception(*info))))
        handle.flush()
        handle.close()
    except OSError:
        pass
    _write_meta(path, _state.get("columns", []), _state.get("ok", False),
                _state["errors"])


def _min_height():
    """The ride height at which the car bottoms out, if the game reports it."""
    try:
        return ac.getCarMinHeight(0)
    except Exception:
        return 0.0


def acMain(ac_version):
    """Called by the game when the app is initialised."""
    config = _read_config()
    _state["config"] = config
    _state["last_sample"] = time.time()
    return "AC Telemetry Logger"


def _the_same_frame(row):
    """Whether the game handed over the frame it handed over last time.

    It does that while it is paused or loading: the channels go on answering
    with the values they had, so the frame is identical to the one before it
    in every channel.

    Measured on a real log: 16621 of 21425 rows were the row before them, in
    one run of 16551, which is 313 seconds of a session that lasted 447. Every
    share and every average taken over the samples was then four parts nothing
    and one part driving.

    So such a frame is counted and not written. The next frame that carries
    new state keeps its own time, so the gap stays visible in the log.
    """
    if row == _state.get("last_row"):
        _state["repeated"] = _state.get("repeated", 0) + 1
        return True
    _state["last_row"] = row
    return False


def _close_log():
    """Close the log file that is open, if one is."""
    handle = _state.get("handle")
    if handle is None:
        return
    try:
        handle.flush()
        handle.close()
    except Exception:
        pass
    _state["handle"] = None


def acUpdate(deltaT):
    """Called by the game every frame."""
    _relay_controls()
    _relay_setup()
    _relay_drive()

    if _state["handle"] is None:
        # Wait until a car is actually there, so the channel shapes are
        # probed against a real car and the header matches the data.
        try:
            connected = ac.isConnected(0)
        except Exception:
            connected = False
        if not connected:
            return
        try:
            if _open_log(_state["config"]) is None:
                return
        except Exception:
            _note_error("opening the log", sys.exc_info())
            return

    now = time.time()
    interval = 1.0 / _state["config"]["sample_hz"]
    if now - _state["last_sample"] < interval:
        return
    _state["last_sample"] = now

    try:
        row = _read_values(_state["plan"])
    except Exception:
        # A channel that misbehaves must not cost the whole session: the
        # sample is skipped, the failure is recorded beside the log, and
        # the next tick tries again.
        _note_error("reading the channels", sys.exc_info())
        return

    if _the_same_frame(row):
        return

    if _the_session_started_again(row):
        # The session has been replaced, so the laps of this one belong in a
        # file of their own: a reader has to be able to tell this session's
        # laps from the laps of the session before it.
        #
        # The file that is open is closed and a new one is opened, and the
        # row that says so is the first row of the new file.
        _close_log()
        try:
            if _open_log(_state["config"]) is None:
                return
        except Exception:
            _note_error("opening the log for the new session", sys.exc_info())
            return

    handle = _state["handle"]
    try:
        handle.write("{0:.3f},{1}\n".format(now - _state["started"], ",".join(row)))
        _state["rows"] += 1
        # Flushed often enough that a game that is closed, or a crash,
        # costs a fraction of a second of the session and not all of it.
        if _state["rows"] % 10 == 0:
            handle.flush()
        _note_ok()
    except Exception:
        _note_error("writing the row", sys.exc_info())
        _state["handle"] = None
