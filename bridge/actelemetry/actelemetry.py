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
import time

import ac
import acsys

CONFIG_FILE = "config.ini"
DEFAULT_OUTPUT_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "ACAutoTune",
    "telemetry",
)
DEFAULT_SAMPLE_HZ = 50.0

# label -> (acsys attribute name, "car" or "wheel")
#
# "car"  -- one reading for the whole car, or a tuple of them
# "wheel" -- one reading per corner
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
    ("mz", "Mz", "car"),
    ("local_velocity", "LocalVelocity", "car"),
    ("local_angular_velocity", "LocalAngularVelocity", "car"),
    ("spline_position", "NormalizedSplinePosition", "car"),
    ("slip_angle", "SlipAngle", "wheel"),
    ("slip_angle_patch", "SlipAngleContactPatch", "wheel"),
    ("slip_ratio", "SlipRatio", "wheel"),
    ("tyre_slip", "TyreSlip", "wheel"),
    ("load", "Load", "wheel"),
    ("camber_deg", "CamberDeg", "wheel"),
    ("toe_in_deg", "ToeInDeg", "wheel"),
    ("dynamic_pressure", "DynamicPressure", "wheel"),
    ("core_temp_c", "CurrentTyresCoreTemp", "wheel"),
    ("tyre_temp", "LastTyresTemp", "wheel"),
    ("loaded_radius", "TyreLoadedRadius", "wheel"),
    ("ride_height_m", "RideHeight", "car"),
    ("aero_cd", "Aero", "car"),
    ("lap_count", "LapCount", "car"),
    ("lap_time_ms", "LapTime", "car"),
    ("last_lap_ms", "LastLap", "car"),
    ("best_lap_ms", "BestLap", "car"),
    ("lap_invalidated", "LapInvalidated", "car"),
    ("drs_enabled", "DrsEnabled", "car"),
    ("kers_charge", "KersCharge", "car"),
    ("engine_limiter", "IsEngineLimiterOn", "car"),
    ("turbo_boost", "TurboBoost", "car"),
    ("tyre_dirty", "TyreDirtyLevel", "car"),
    ("surface_def", "TyreSurfaceDef", "car"),
]

WHEEL_NAMES = ["FL", "FR", "RL", "RR"]

_state = {
    "handle": None,
    "columns": [],
    "shapes": {},
    "channels": [],
    "last_sample": 0.0,
    "started": 0.0,
    "rows": 0,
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


def _shape_of(channel, per_wheel):
    """Work out how a channel returns its values.

    Returns one of:
      ("multi", n)  -- the no-argument call returned a tuple of n
      ("wheel", n)  -- one value per corner, each of n parts
      ("single", 1) -- one value for the car

    For a per-wheel channel the per-wheel call is asked first, and the
    no-argument call is only a fallback. That order matters: a channel like
    the tyre temperatures returns a tuple even when no wheel is named, because
    an unnamed wheel means the front left. Asking the no-argument question
    first therefore reports one wheel's three temperatures as if they were
    the car's three values, and the file ends up with a column per reading
    instead of a column per corner.
    """
    if per_wheel:
        parts = []
        asked = 0
        for index in range(4):
            try:
                part = ac.getCarState(0, channel, index)
            except Exception:
                continue
            asked += 1
            if isinstance(part, (tuple, list)):
                parts.append(len(part))
            else:
                parts.append(1)
        if asked == 4 and parts and all(p == parts[0] for p in parts):
            return ("wheel", parts[0])

    value = _get_state(channel)
    if isinstance(value, (tuple, list)):
        return ("multi", len(value))
    return ("single", 1)


def _corners_differ(channel):
    """Whether a per-wheel channel really returns a different value per corner.

    The game answers a per-wheel channel with the default corner's value
    repeated when no wheel is named, and it does that quietly. A log whose
    "four" columns are four copies of the front left is worse than a log
    with no such column, because it looks like data.

    So the corners are compared over a handful of samples, and a channel
    that does not vary is reported as not per-wheel in the session's
    settings file.
    """
    samples = []
    for _ in range(8):
        row = []
        ok = True
        for index in range(4):
            try:
                value = ac.getCarState(0, channel, index)
            except Exception:
                ok = False
                break
            if isinstance(value, (tuple, list)):
                value = value[0] if value else None
            row.append(value)
        if not ok:
            continue
        if None in row:
            continue
        samples.append(row)
        if len(samples) >= 3:
            break
    if len(samples) < 2:
        return False
    for row in samples:
        for index in range(1, 4):
            if abs(float(row[index]) - float(row[0])) > 1e-9:
                return True
    return False


def _build_columns():
    """Decide the columns and the shapes, from the channels that exist.

    The resolved channel objects are kept in the state as well, so the
    per-sample path does not look them up again.
    """
    columns = []
    shapes = []
    channels = []
    for label, attribute, per_wheel in CHANNELS:
        channel = _channel_of(attribute)
        if channel is None:
            continue
        channels.append((label, channel, per_wheel))
        kind, count = _shape_of(channel, per_wheel == "wheel")
        if kind == "multi":
            for index in range(count):
                columns.append("{0}_{1}".format(label, index))
                shapes.append(("multi", index))
        elif kind == "wheel":
            for wheel_index, wheel_name in enumerate(WHEEL_NAMES):
                for part in range(count):
                    if count == 1:
                        columns.append("{0}_{1}".format(label, wheel_name))
                    else:
                        columns.append("{0}_{1}_{2}".format(label, wheel_name, part))
                    shapes.append(("wheel", (wheel_index, part)))
        else:
            columns.append(label)
            shapes.append(("single", 0))
    _state["channels"] = channels
    return columns, shapes


def _read_values():
    """Read every channel for this tick and flatten it to a row of strings."""
    row = []
    for _label, channel, per_wheel in _state["channels"]:
        if per_wheel == "wheel":
            for index in range(4):
                try:
                    value = ac.getCarState(0, channel, index)
                except Exception:
                    value = None
                if isinstance(value, (tuple, list)):
                    for part in value:
                        row.append("" if part is None else "{0:.4f}".format(float(part)))
                elif value is None:
                    row.append("")
                else:
                    row.append("{0:.4f}".format(float(value)))
        else:
            value = _get_state(channel)
            if isinstance(value, (tuple, list)):
                for part in value:
                    row.append("" if part is None else "{0:.4f}".format(float(part)))
            elif value is None:
                row.append("")
            else:
                row.append("{0:.4f}".format(float(value)))
    return row


def _open_log(config):
    """Open the log file and write its header."""
    folder = config["output_dir"]
    if not os.path.isdir(folder):
        try:
            os.makedirs(folder)
        except OSError:
            return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(folder, "ac-{0}.csv".format(stamp))
    try:
        handle = open(path, "w")
    except OSError:
        return None

    columns, shapes = _build_columns()
    handle.write("time_s,")
    handle.write(",".join(columns))
    handle.write("\n")

    # The session's metadata goes beside the data rather than into it, so the
    # CSV stays a clean table with one header and one row per sample.
    try:
        meta = open(path[:-4] + ".meta", "w")
        meta.write("min_height_m={0}\n".format(_min_height()))
        meta.write("sample_hz={0}\n".format(config["sample_hz"]))
        meta.write("columns={0}\n".format(len(columns)))
        # A per-wheel channel whose corners do not differ is really the
        # default corner repeated. Say so, rather than let it be read as
        # four corners of data.
        for label, channel, per_wheel in _state["channels"]:
            if per_wheel != "wheel":
                continue
            if not _corners_differ(channel):
                meta.write("not_per_wheel={0}\n".format(label))
        meta.close()
    except OSError:
        pass

    _state["handle"] = handle
    _state["columns"] = columns
    _state["shapes"] = shapes
    _state["started"] = time.time()
    return handle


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


def acUpdate(deltaT):
    """Called by the game every frame."""
    if _state["handle"] is None:
        # Wait until a car is actually there, so the channel shapes are
        # probed against a real car and the header matches the data.
        try:
            connected = ac.isConnected(0)
        except Exception:
            connected = False
        if not connected:
            return
        if _open_log(_state["config"]) is None:
            return

    now = time.time()
    interval = 1.0 / _state["config"]["sample_hz"]
    if now - _state["last_sample"] < interval:
        return
    _state["last_sample"] = now

    row = _read_values()
    handle = _state["handle"]
    try:
        handle.write("{0:.3f},{1}\n".format(now - _state["started"], ",".join(row)))
        _state["rows"] += 1
        if _state["rows"] % 2000 == 0:
            handle.flush()
    except (OSError, ValueError):
        _state["handle"] = None
