"""The lap times Assetto Corsa already knows about.

Two files in the user's data folder hold the lap-time history, and they answer
two different questions:

* ``personalbest.ini`` - the best lap ever driven for each car on each track.
* ``Progress/Sessions/<session>.json`` - every lap of every driver in a
  session, with the sector times, the tyre compound and the number of track
  limit violations.

Both name the car and the track in the game's own ids, and both write a track
that has more than one layout as ``<TRACK>-<LAYOUT>``. Nothing here is
interpreted: the times stay in milliseconds, the sector times stay as they
were recorded, and a lap the game marked invalid stays invalid.

The one number this module computes is the variability of a set of lap times,
because the question "is this the car or is this the driver?" cannot be
answered by looking at a symptom alone. A symptom that stays constant while
the pace swings around belongs to the car; a symptom that comes and goes with
the pace belongs to the driving.
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .ini import IniSection, find_section, read_ini

__all__ = [
    "LapRecord",
    "LapTimeError",
    "PersonalBest",
    "SessionInfo",
    "SessionRecord",
    "driver_laps",
    "list_sessions",
    "pace_variability",
    "read_personal_bests",
    "read_session",
    "split_track_layout",
]


class LapTimeError(RuntimeError):
    """Raised when a lap-time record cannot be read."""


@dataclass(frozen=True)
class PersonalBest:
    """The best lap the driver has set for one car on one track layout.

    ``car_id`` keeps the casing of the file, which is upper-case because the
    game writes it that way. The game's own car folders are lower-case, so a
    caller that wants to match a car folder should lower-case it.

    ``layout_id`` is empty for a track that has only one layout.
    """

    car_id: str
    track_id: str
    layout_id: str
    lap_time_ms: int
    date_ms: int | None


@dataclass(frozen=True)
class LapRecord:
    """One lap, as the game recorded it.

    ``time_ms`` is negative for a lap the game declared invalid, which is what
    :attr:`is_valid` reports. ``sectors_ms`` holds the three sector times in
    milliseconds, in the order the game wrote them.

    ``lap_number`` counts the laps of this car within its session, so it
    restarts for every car.
    """

    lap_number: int
    car_index: int
    time_ms: int
    sectors_ms: tuple[int, ...]
    cuts: int
    tyre: str

    @property
    def is_valid(self) -> bool:
        """Whether the game accepted this lap as a timed lap."""
        return self.time_ms >= 0


@dataclass(frozen=True)
class SessionInfo:
    """One session within a session record.

    The conditions are the ones the game wrote into the session's own
    ``race.ini``, so they describe the whole session rather than one lap.
    """

    track_id: str
    layout_id: str
    name: str
    event: int
    session_type: int
    duration_minutes: int
    ambient_c: float | None
    road_c: float | None
    weather: str | None


@dataclass(frozen=True)
class SessionRecord:
    """Everything the game wrote down about one session.

    ``players`` holds one ``(name, car id)`` pair per player index, and a lap
    refers to its driver by that index. A name may be empty, because the game
    lists the AI cars as players too.

    ``laps`` holds the laps of every session in the file, and ``best_laps``
    the best lap per car index.
    """

    path: Path
    track_id: str
    layout_id: str
    players: tuple[tuple[str, str], ...]
    sessions: tuple[SessionInfo, ...]
    laps: tuple[LapRecord, ...]
    best_laps: dict[int, int]
    car_id: str | None
    ai_level: int | None


def split_track_layout(value: str, known_tracks: Sequence[str] = ()) -> tuple[str, str]:
    """Split a ``<TRACK>-<LAYOUT>`` identifier into its two parts.

    The layout is optional: ``ST_MAYONGTK`` is a track with no layout, and
    ``MIAMI_F1-LAYOUT_F1_2026`` is the F1 layout of Miami.

    A track id may itself contain a hyphen -- the install ships
    ``trento-bondone`` -- so splitting on the first hyphen is only a guess.
    Given the install's track list, the longest track id that matches wins,
    and only what follows it is the layout.

    Both parts come back lower-cased, because that is how the game spells its
    own folder names (``ks_monza66``, ``junior``).
    """
    text = value.strip()
    lowered = text.lower()

    if known_tracks:
        best = ""
        for candidate in known_tracks:
            name = candidate.strip().lower()
            if not name:
                continue
            if (lowered == name or lowered.startswith(name + "-")) and len(name) > len(best):
                best = name
        if best:
            if lowered == best:
                return best, ""
            return best, lowered[len(best) + 1 :]

    track, separator, layout = text.partition("-")
    if not separator:
        return track.lower(), ""
    return track.lower(), layout.lower()


def read_personal_bests(path: Path, known_tracks: Sequence[str] = ()) -> tuple[PersonalBest, ...]:
    """Read the personal bests the game keeps for the driver.

    The file is an INI whose section names are ``<CAR_ID>@<TRACK>``, both
    written in upper case. The track may carry a layout, written
    ``<TRACK>-<LAYOUT>``.

    A section without a ``TIME`` is skipped rather than reported as a
    failure: the game writes such a section when a car has been tried on a
    track and no lap was ever completed.

    The result is sorted by car and then by track.
    """
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise LapTimeError(f"cannot read personal bests {path}: {error}") from error

    bests: list[PersonalBest] = []
    for section in read_ini(text):
        car_id, separator, track_part = section.name.rpartition("@")
        if not separator:
            continue

        raw_time = section.get("TIME")
        if raw_time is None:
            continue
        try:
            lap_time_ms = int(raw_time.strip())
        except ValueError as error:
            raise LapTimeError(
                f"{path}: section [{section.name}] has a non-numeric TIME {raw_time!r}"
            ) from error

        track_id, layout_id = split_track_layout(track_part, known_tracks)
        bests.append(
            PersonalBest(
                car_id=car_id.strip(),
                track_id=track_id,
                layout_id=layout_id,
                lap_time_ms=lap_time_ms,
                date_ms=_optional_int(section.get("DATE")),
            )
        )

    return tuple(sorted(bests, key=lambda best: (best.car_id, best.track_id, best.layout_id)))


def list_sessions(progress_root: Path) -> list[Path]:
    """The session record files, in the order the game wrote them.

    ``progress_root`` may be either the ``Progress`` folder or the
    ``Sessions`` folder inside it. Both are accepted, because the two names
    are easy to confuse and the answer is the same either way. A folder that
    does not exist yields no files rather than an error: a driver who has
    never driven has no session records.
    """
    root = Path(progress_root)
    folder = root / "Sessions"
    if not folder.is_dir():
        folder = root
    if not folder.is_dir():
        return []

    return sorted(
        (path for path in folder.iterdir() if path.is_file() and path.suffix.lower() == ".json"),
        key=lambda path: path.name,
    )


def read_session(path: Path, known_tracks: Sequence[str] = ()) -> SessionRecord:
    """Read one session record.

    The game writes one JSON file per session under ``Progress/Sessions``.
    The file holds the laps of every driver in the session, and the game's own
    ``race.ini`` for the session as text, which is where the conditions, the
    player's car and the AI level come from.

    A lap whose time is negative is kept as it was written: the game marks
    such a lap invalid, and dropping it would hide the fact that it happened.
    """
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise LapTimeError(f"cannot read session {path}: {error}") from error

    try:
        document = json.loads(raw)
    except json.JSONDecodeError as error:
        raise LapTimeError(f"cannot parse session {path}: {error}") from error
    if not isinstance(document, dict):
        raise LapTimeError(f"cannot parse session {path}: the file is not a JSON object")

    race_ini = read_ini(str(document.get("__raceIni") or ""))
    race = find_section(race_ini, "RACE")
    temperature = find_section(race_ini, "TEMPERATURE")
    weather = find_section(race_ini, "WEATHER")

    track_id, layout_id = _track_and_layout(str(document.get("track") or ""), race)

    players = tuple(
        (str(entry.get("name") or ""), str(entry.get("car") or ""))
        for entry in _dicts(document.get("players"))
    )

    ambient_c = temperature.get_float("AMBIENT") if temperature is not None else None
    road_c = temperature.get_float("ROAD") if temperature is not None else None
    weather_name = weather.get("NAME") if weather is not None else None

    session_infos: list[SessionInfo] = []
    laps: list[LapRecord] = []
    best_laps: dict[int, int] = {}

    for entry in _dicts(document.get("sessions")):
        session_infos.append(
            SessionInfo(
                track_id=track_id,
                layout_id=layout_id,
                name=str(entry.get("name") or ""),
                event=int(entry.get("event") or 0),
                session_type=int(entry.get("type") or 0),
                duration_minutes=int(entry.get("duration") or 0),
                ambient_c=ambient_c,
                road_c=road_c,
                weather=weather_name,
            )
        )
        laps.extend(_lap_record(lap) for lap in _dicts(entry.get("laps")))
        for best in _dicts(entry.get("bestLaps")):
            car_index = int(best.get("car") or 0)
            time_ms = int(best.get("time") or 0)
            previous = best_laps.get(car_index)
            if previous is None or time_ms < previous:
                best_laps[car_index] = time_ms

    return SessionRecord(
        path=path,
        track_id=track_id,
        layout_id=layout_id,
        players=players,
        sessions=tuple(session_infos),
        laps=tuple(laps),
        best_laps=best_laps,
        car_id=race.get("MODEL") if race is not None else None,
        ai_level=race.get_int("AI_LEVEL") if race is not None else None,
    )


def driver_laps(record: SessionRecord, driver_name: str) -> tuple[LapRecord, ...]:
    """The laps one driver drove in a session.

    A driver is named in ``players``; the name is matched without regard to
    case or surrounding spaces. Two entries may carry the same name, because
    the game records every car separately, so the laps of every matching car
    are returned.
    """
    wanted = driver_name.strip().casefold()
    indexes = {
        index
        for index, (name, _car_id) in enumerate(record.players)
        if name.strip().casefold() == wanted
    }
    return tuple(lap for lap in record.laps if lap.car_index in indexes)


def pace_variability(times_ms: Sequence[int]) -> float:
    """How much the pace varies across a set of lap times.

    The coefficient of variation: the standard deviation of the lap times
    divided by their mean. It is dimensionless, so a car and a driver can be
    compared with the same number, and it is what the car-versus-driver
    question needs -- a symptom that stays constant while the pace swings
    around belongs to the car, and a symptom that comes and goes with the
    pace belongs to the driving.

    The standard deviation is that of the set as given, not of a larger
    population it is a sample of. Laps the game marked invalid are ignored.
    Fewer than two valid laps, or a mean of zero, give ``0.0``: there is no
    variation to report.
    """
    times = [float(time_ms) for time_ms in times_ms if time_ms >= 0]
    if len(times) < 2:
        return 0.0
    mean = statistics.fmean(times)
    if mean == 0.0:
        return 0.0
    return statistics.pstdev(times) / mean


# --- internals -----------------------------------------------------------


def _dicts(value: object) -> list[dict]:
    """The entries of a JSON array that are objects, ignoring anything else."""
    if not isinstance(value, list):
        return []
    return [entry for entry in value if isinstance(entry, dict)]


def _optional_int(raw: str | None) -> int | None:
    """Read an optional integer, treating an unreadable one as absent."""
    if raw is None:
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None


def _lap_record(lap: dict) -> LapRecord:
    """Turn one lap of the JSON into a :class:`LapRecord`."""
    sectors = lap.get("sectors")
    return LapRecord(
        lap_number=int(lap.get("lap") or 0),
        car_index=int(lap.get("car") or 0),
        time_ms=int(lap.get("time") if lap.get("time") is not None else -1),
        sectors_ms=tuple(int(value) for value in sectors) if isinstance(sectors, list) else (),
        cuts=int(lap.get("cuts") or 0),
        tyre=str(lap.get("tyre") or ""),
    )


def _track_and_layout(
    raw_track: str, race: IniSection | None, known_tracks: Sequence[str] = ()
) -> tuple[str, str]:
    """The track and layout of a session.

    The session's own ``race.ini`` is preferred, because it states the track
    and the layout as two separate values. The file's own ``track`` field is
    the fallback, and it joins the two with a hyphen.
    """
    if race is not None:
        track = race.get("TRACK")
        if track:
            return track.strip().lower(), (race.get("CONFIG_TRACK") or "").strip().lower()
    return split_track_layout(raw_track, known_tracks)
