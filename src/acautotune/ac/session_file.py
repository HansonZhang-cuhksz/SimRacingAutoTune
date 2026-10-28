"""The session the game is set up to run.

The game keeps the session it will run in its own file, `cfg/race.ini`: the
track, the car, and what kind of session it is. The program reads it so that
it can say what the game is waiting for, because the game waits at its main
menu for somebody to press Drive.

The file is the user's own, and the game rewrites it. Nothing here writes to
it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .ini import find_section, read_ini

#: The session types the game knows.
#:
#: The number is the game's own, and the name is what the game shows.
SESSION_TYPES = {
    1: "Practice",
    2: "Qualifying",
    3: "Race",
    4: "Hotlap",
    5: "Time Attack",
    6: "Rampage",
    7: "Free Practice",
}


@dataclass(frozen=True)
class SessionFile:
    """The session the game is set up to run."""

    track_id: str = ""
    car_id: str = ""
    session_name: str = ""
    session_type: int | None = None
    cars: int = 1

    @property
    def kind(self) -> str:
        """What kind of session it is, in the game's own words."""
        if self.session_type is None:
            return self.session_name or "session"
        return SESSION_TYPES.get(self.session_type, f"session {self.session_type}")

    def describe(self) -> str:
        """One line saying what the game is waiting for."""
        parts = []
        if self.session_type is not None:
            parts.append(self.kind)
        elif self.session_name:
            parts.append(self.session_name)
        if self.track_id:
            parts.append(f"at {self.track_id}")
        if self.car_id:
            parts.append(f"with the {self.car_id}")
        if not parts:
            return "the session the game is set up to run"
        return " ".join(parts)


def read_session_file(path: Path) -> SessionFile:
    """The session the game is set up to run.

    A file that is not there, or that does not say, gives an empty session
    rather than an error: the game is the authority on what it is about to
    run, and the program only reads it to say what it is waiting for.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return SessionFile()

    sections = read_ini(text)
    race = find_section(sections, "RACE")
    session = find_section(sections, "SESSION_0")

    track = race.get("TRACK", "") if race is not None else ""
    car = race.get("MODEL", "") if race is not None else ""
    cars = race.get_int("CARS", 1) if race is not None else 1

    name = session.get("NAME", "") if session is not None else ""
    kind = session.get_int("TYPE") if session is not None else None

    return SessionFile(
        track_id=track or "",
        car_id=car or "",
        session_name=name or "",
        session_type=kind,
        cars=cars if cars is not None else 1,
    )
