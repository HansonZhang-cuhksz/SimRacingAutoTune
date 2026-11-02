"""Reading and writing the setup files the game saves.

A saved setup is a flat INI of one-section-per-adjustment files. Two kinds of
section appear, and they must be told apart:

* an **adjustment**, which has a single `VALUE` key -- `[PRESSURE_LF] VALUE=23`
* **metadata**, which has other keys -- `[CAR] MODEL=bmw_z4_gt3`,
  `[__EXT_PATCH] VERSION=0.2.11`

The rule is structural rather than a list of known names, because the set of
sections varies from car to car and the game adds its own. A section with a
`VALUE` is an adjustment; anything else is metadata and is carried through
untouched.

Values are stored in whatever representation the parameter declares, so this
module never assumes. A parameter the car's own data does not describe is
carried as an opaque number and cannot be changed -- changing a value whose
range is unknown is how setups get broken.

Writing preserves the section order the game uses, which is alphabetical, and
writes metadata exactly as it was read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .cars import CarSpec, SetupParameter, pressure_floor
from .ini import read_ini


class SetupError(RuntimeError):
    """Raised when a setup cannot be read or a change cannot be made."""


@dataclass(frozen=True)
class SetupValues:
    """One saved setup: its adjustment values and its metadata.

    `values` holds the *stored* form of each adjustment, which is what the
    game reads. `metadata` holds the sections that are not adjustments, as
    raw lines so they can be written back exactly as they came.

    `text` is the file the values were read from, unchanged. A setup is a
    document the tool edits rather than one it rebuilds, so a file that is
    read and written back is the same file byte for byte: the order of the
    sections, the blank lines between them and the line endings all stay as
    they were. A setup that was not read from a file has no text, and is
    written in the game's own form.
    """

    values: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, list[str]] = field(default_factory=dict)
    model: str | None = None
    text: str = ""

    def get(self, key: str) -> float | None:
        return self.values.get(key.upper())

    def with_value(self, key: str, stored: float) -> SetupValues:
        """The same setup with one adjustment changed."""
        return self.with_values({key: stored})

    def with_values(self, changes: dict[str, float]) -> SetupValues:
        """The same setup with some adjustments changed.

        The change is made in the text of the file as well as in the values,
        so that the file that is written back is the file that was read with
        the one adjustment changed.
        """
        values = dict(self.values)
        text = self.text
        for key, stored in changes.items():
            name = key.upper()
            values[name] = stored
            text = _set_value_in_text(text, name, stored)
        return SetupValues(
            values=values,
            metadata=dict(self.metadata),
            model=self.model,
            text=text,
        )


def _set_value_in_text(text: str, name: str, stored: float) -> str:
    """The text of a file with one adjustment's value changed.

    Where a file holds the same section more than once, the last one is the
    one in force, and that is the one that is changed.
    """
    if not text:
        return text
    pattern = re.compile(
        r"(\[" + re.escape(name) + r"\]\s*\r?\n\s*VALUE\s*=\s*)([^\r\n]*)",
        re.IGNORECASE,
    )
    matches = list(pattern.finditer(text))
    if not matches:
        return text
    last = matches[-1]
    return text[: last.start(2)] + _format_value(stored) + text[last.end(2) :]


def read_setup(path: Path) -> SetupValues:
    """Read a setup file.

    The file is read as bytes and decoded here, so that the line endings it
    uses are seen as they are: reading it as text would quietly change them
    and the file could not be written back the way it was found.
    """
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise SetupError(f"cannot read setup {path}: {error}") from error
    text = raw.decode("utf-8", errors="replace")

    values: dict[str, float] = {}
    metadata: dict[str, list[str]] = {}
    model: str | None = None

    for section in read_ini(text):
        if "VALUE" in section.values:
            raw = section.values["VALUE"]
            try:
                values[section.name.upper()] = float(raw)
            except ValueError:
                # A non-numeric VALUE is not something the game would write,
                # but it must survive a read rather than crash the tool.
                metadata[section.name.upper()] = [f"VALUE={raw}"]
            continue
        lines = [f"{key}={value}" for key, value in section.values.items()]
        metadata[section.name.upper()] = lines
        if section.name.upper() == "CAR":
            model = section.get("MODEL")

    return SetupValues(
        values=values,
        metadata=metadata,
        model=model,
        text=text,
    )


def _format_value(stored: float) -> str:
    """Write a number the way the game does: no trailing zeros on integers."""
    if stored == int(stored):
        return str(int(stored))
    return repr(stored)


def write_setup(path: Path, setup: SetupValues) -> Path:
    """Write a setup file.

    A setup that was read from a file is written back as that file with the
    adjustments it holds, so the order of the sections, the blank lines
    between them and the line endings all stay as they were. A setup that
    was not read from a file is written in the game's own form: the
    sections in alphabetical order, a blank line after each, and line feeds.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        if setup.text:
            handle.write(setup.text)
            return path
        blocks: list[str] = []
        names = sorted(set(setup.values) | set(setup.metadata))
        for name in names:
            lines = [f"[{name}]"]
            if name in setup.values:
                lines.append(f"VALUE={_format_value(setup.values[name])}")
            else:
                lines.extend(setup.metadata[name])
            blocks.append("\n".join(lines) + "\n\n")
        handle.write("".join(blocks))
    return path


# --- changing a value ---------------------------------------------------


def _parameter(spec: CarSpec, key: str) -> SetupParameter:
    parameter = spec.parameters.get(key.upper())
    if parameter is None:
        known = ", ".join(sorted(spec.parameters)[:12])
        raise SetupError(
            f"{spec.car_id} does not declare {key!r}. "
            f"The parameters it does declare start with: {known}"
        )
    return parameter


def set_physical(spec: CarSpec, setup: SetupValues, key: str, physical: float) -> SetupValues:
    """Set an adjustment to a physical value.

    The physical value is converted into whatever the parameter stores, and
    the result is checked against the declared range before it is accepted.
    """
    parameter = _parameter(spec, key)
    if not parameter.physical_is_legal(physical):
        raise SetupError(
            f"{key} = {physical} is outside the range {spec.car_id} declares "
            f"({parameter.minimum}..{parameter.maximum} step {parameter.step})"
        )
    floor = pressure_floor(spec, parameter.key)
    if floor is not None and physical < floor:
        raise SetupError(
            f"{key} = {physical:g} is below the {floor:g} psi {spec.car_id} is set "
            "up with when cold, which is off the car's own recommendation"
        )
    stored = parameter.from_physical(physical)
    if not parameter.is_legal(stored):
        raise SetupError(
            f"{key} = {physical} does not land on a legal value for {spec.car_id} "
            f"({parameter.minimum}..{parameter.maximum} step {parameter.step})"
        )
    return setup.with_value(parameter.key, stored)


def nudge(spec: CarSpec, setup: SetupValues, key: str, clicks: int) -> SetupValues:
    """Move an adjustment by a number of clicks.

    This is the operation a mechanic actually performs: "one click softer on
    the front anti-roll bar". A click-index parameter moves by one index; a
    physical parameter moves by one declared step, because that is what the
    game's own slider does.
    """
    parameter = _parameter(spec, key)
    current = setup.get(parameter.key)
    if current is None:
        raise SetupError(f"{key} is not set in this setup, so it cannot be nudged")

    stored = current + clicks if parameter.stores_click_index else current + clicks * parameter.step

    if not parameter.is_legal(stored):
        raise SetupError(
            f"moving {key} by {clicks} click(s) lands on {stored}, outside the range "
            f"{spec.car_id} declares ({parameter.minimum}..{parameter.maximum} step {parameter.step})"
        )
    return setup.with_value(parameter.key, stored)


def physical_value(spec: CarSpec, setup: SetupValues, key: str) -> float:
    """Read an adjustment in physical units, whatever it is stored as."""
    parameter = _parameter(spec, key)
    stored = setup.get(parameter.key)
    if stored is None:
        raise SetupError(f"{key} is not set in this setup")
    return parameter.to_physical(stored)


#: The adjustments a driver thinks about as soft and stiff.
#:
#: Only these are described that way. A toe change is not the car getting
#: softer, and calling it that is a wrong statement in the tool's own output:
#: the driver reading "TOE_OUT_LF: mark 5 -> 4 (-1 mark, softer)" is told about
#: compliance when the change was to the angle the wheels point at.
SOFTNESS_PREFIXES = ("SPRING_RATE", "ARB", "DAMP")


def _the_way_it_moved(parameter: SetupParameter, moved: float) -> str:
    """The word for a change of a stored value, in the words that fit it.

    A spring, a bar and a damper go softer and stiffer. Everything else goes
    down and up, which is true of every adjustment and cannot say something
    about the car that is not so.
    """
    down = moved < 0
    if parameter.key.startswith(SOFTNESS_PREFIXES):
        return "softer" if down else "stiffer"
    return "down" if down else "up"


def describe_change(spec: CarSpec, parameter: SetupParameter, before: float, after: float) -> str:
    """How a change reads to a driver.

    A click-index parameter is shown on the setup screen as a mark, and that is
    the number the driver has to set. The physical value behind the mark is
    useful, but it is the second half of the sentence, not the first: the
    screen says "ARB Front 4", so the answer to "how many clicks" is
    "3 marks", and quoting 55 000 N/m would be the wrong unit to say it in.

    `before` and `after` are the stored values.
    """
    if parameter.stores_click_index:
        moved = after - before
        direction = _the_way_it_moved(parameter, moved)
        plural = "" if abs(moved) == 1 else "s"
        return (
            f"{parameter.key}: mark {before:g} -> {after:g} "
            f"({moved:+g} mark{plural}, {direction}; "
            f"physical {parameter.to_physical(before):g} -> {parameter.to_physical(after):g})"
        )
    moved = after - before
    direction = _the_way_it_moved(parameter, moved)
    return f"{parameter.key}: {before:g} -> {after:g} ({moved:+g}, {direction})"


def diff(spec: CarSpec, left: SetupValues, right: SetupValues) -> dict[str, float]:
    """The physical difference between two setups, per parameter.

    Only parameters both setups declare are compared: a value the car does
    not describe has no physical meaning we can state.
    """
    changes: dict[str, float] = {}
    for key in sorted(set(left.values) & set(right.values)):
        parameter = spec.parameters.get(key)
        if parameter is None:
            continue
        before = parameter.to_physical(left.values[key])
        after = parameter.to_physical(right.values[key])
        if before != after:
            changes[key] = after - before
    return changes


# --- finding setups ------------------------------------------------------


def setups_dir(setups_root: Path, car_id: str, track_id: str) -> Path:
    """The folder the game keeps a car's setups for a track in."""
    return setups_root / car_id / track_id


def list_setups(setups_root: Path, car_id: str, track_id: str) -> list[Path]:
    """Every setup saved for a car on a track."""
    folder = setups_dir(setups_root, car_id, track_id)
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.iterdir() if path.suffix.lower() == ".ini")


def find_setup(setups_root: Path, car_id: str, track_id: str, name: str) -> Path | None:
    """One named setup, by file name without the extension."""
    folder = setups_dir(setups_root, car_id, track_id)
    candidate = folder / f"{name}.ini"
    if candidate.is_file():
        return candidate
    return None


def last_setup_path(setups_root: Path, car_id: str) -> Path | None:
    """Where the game keeps the setup the car was last running."""
    candidate = setups_root / car_id / "generic" / "last.ini"
    if candidate.is_file():
        return candidate
    car_folder = setups_root / car_id
    if car_folder.is_dir():
        for track_folder in car_folder.iterdir():
            if track_folder.is_dir():
                track_last = track_folder / "last.ini"
                if track_last.is_file():
                    return track_last
                ini_files = sorted(track_folder.glob("*.ini"))
                if ini_files:
                    return ini_files[0]
    return None


def default_setup(spec: CarSpec) -> SetupValues:
    """A legal baseline setup synthesized from the car's own declarations.

    When the driver has not yet saved a setup for this car, this produces a
    valid baseline setup respecting each parameter's declared representation
    (physical or click index), using the car's static tyre pressures from its
    tyres compound definition.
    """
    values: dict[str, float] = {}
    for key, param in spec.parameters.items():
        if param.stores_click_index:
            values[key] = float((param.click_count - 1) // 2)
        else:
            floor = pressure_floor(spec, key)
            if floor is not None and param.physical_is_legal(floor):
                values[key] = float(floor)
            elif param.step > 0:
                mid = (
                    param.minimum
                    + round(((param.maximum - param.minimum) / 2) / param.step)
                    * param.step
                )
                values[key] = float(mid)
            else:
                values[key] = float((param.minimum + param.maximum) / 2)
    return SetupValues(values=values, model=spec.car_id)


_LOG_NAME = re.compile(r"ac-(\d{8})-(\d{6})")


def _log_start(path: Path) -> datetime | None:
    """When a telemetry log's session started, from the name the bridge gave it."""
    match = _LOG_NAME.search(path.name)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1) + match.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None


def setup_between(
    setups_root: Path, car_id: str, start: datetime, end: datetime
) -> SetupValues | None:
    """The setup the game recorded between two times, if it recorded one then.

    The game writes the setup it used to `setups/<car>/generic/last.ini`.
    That file is the only record of what the car was actually running: a
    telemetry log does not say, and the setup saved under a name may be a
    different one entirely.

    It only counts as the session's setup if it was written during that
    session. When the driver changes the setup in the garage afterwards the
    file moves out of the window, and the tool says it does not know rather
    than attributing a setup to a session that did not run it.
    """
    last = last_setup_path(setups_root, car_id)
    if last is None:
        return None
    try:
        written = datetime.fromtimestamp(last.stat().st_mtime)
    except OSError:
        return None
    if written < start - timedelta(minutes=1):
        return None
    if written > end + timedelta(minutes=10):
        return None
    try:
        return read_setup(last)
    except SetupError:
        return None


def differences(
    expected: dict[str, float],
    actual: dict[str, float],
    ignore: tuple[str, ...] = (),
) -> list[tuple[str, float, float | None]]:
    """Every adjustment that is not where it was expected to be.

    The setup a prescription was made from and the setup the game recorded
    for the session that followed it are compared, and the adjustments the
    change was about are left out: those are supposed to differ. What is
    left is what else changed, and a session that changed more than the
    one adjustment is not a measurement of that adjustment.
    """
    found: list[tuple[str, float, float | None]] = []
    for key, value in sorted(expected.items()):
        if key in ignore:
            continue
        other = actual.get(key)
        if other is None or abs(other - value) > 1e-9:
            found.append((key, value, other))
    return found


def session_setup(setups_root: Path, car_id: str, log_path: Path) -> SetupValues | None:
    """The setup a session was run with, when the game recorded it.

    The window is the session's: the log's name carries the time the
    session started, and the log's own timestamp is when it last changed.

    Two records are consulted. The game writes the setup it used to
    `setups/<car>/generic/last.ini`, but it writes that when the session
    ends, so a session that is still running is not in it. The app publishes
    the setup the car is actually running while the session runs, and that is
    the record for the session it was published in.
    """
    start = _log_start(log_path)
    if start is None:
        return None
    try:
        finished = datetime.fromtimestamp(log_path.stat().st_mtime)
    except OSError:
        return None
    found = setup_between(setups_root, car_id, start, finished)
    if found is not None:
        return found
    return _the_published_setup(car_id, start, finished)


def _the_published_setup(car_id: str, start: datetime, finished: datetime) -> SetupValues | None:
    """The setup the app published, when it published one for this session.

    The file is written when the app publishes the setup, and the app
    publishes it when the setup changes, so the file's timestamp is when the
    setup last changed. The setup in effect at the end of a session is
    therefore the published one, as long as it was published before the session
    ended: a setup published afterwards is one the driver changed in the
    garage, and that is not what the session ran.

    Measured on this machine: the app published the setup at 23:53 and the
    session ran from 00:14 to 00:20 and then from 00:21 to 00:28. The setup
    had not changed between them, so it is the setup both sessions ran, and a
    check that wanted the earlier file -- written when the first session
    ended -- would say the second session's setup is unknown.
    """
    from ..reference import channel

    values = channel.the_current_setup_for(car_id)
    if not values:
        return None
    path = channel.SETUP_CURRENT_FILE
    try:
        published = datetime.fromtimestamp(path.stat().st_mtime)
    except OSError:
        return None
    if published > finished + timedelta(minutes=10):
        # Published after the session ended, so it is a setup the driver
        # changed afterwards and not the one the session ran.
        return None
    return SetupValues(values=dict(values))
