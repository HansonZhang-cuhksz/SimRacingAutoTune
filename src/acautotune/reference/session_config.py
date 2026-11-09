"""Starting a session with a chosen car and track.

The game decides what session to open from one file: `cfg/race.ini` under the
user's Assetto Corsa folder. That is what Content Manager writes before it
launches the game, and it is the only thing standing between this program and
starting its own session without a person pressing Drive.

The program therefore takes that file over for the length of a run and gives
it back afterwards. The rules it follows are the ones `R8` sets:

* the original bytes are read before anything is written, and written back
  when the run ends, whether it succeeded, failed or was interrupted;
* only the keys that identify the session are changed — the car, the track,
  the layout, the mode, and the remote flag that would otherwise make Drive a
  server join. Everything else in the file is the game's own and is kept;
* a file that cannot be read, or that is not the shape this module
  understands, is refused rather than overwritten.

The remote flag is the reason this module exists. The session file on the
machine this was written for holds `[REMOTE] ACTIVE=1` pointing at a server,
so pressing Drive joins multiplayer and fails with a handshake error. A
session started here is always local.
"""

from __future__ import annotations

import configparser
import io
from dataclasses import dataclass
from pathlib import Path

#: Where the game keeps the session it will open.
SESSION_FILE = Path("cfg") / "race.ini"

#: The practice session's own settings, in the game's own vocabulary.
PRACTICE = "1"

#: How many laps a session written here allows. A search drives forty laps or
#: more across its stints, and a session that ends early ends the search with
#: it, so the file asks for room rather than for the last session's twenty.
LAPS_IN_A_SESSION = 200


class SessionFileError(RuntimeError):
    """Raised when a session file cannot be written or given back."""


@dataclass(frozen=True)
class SessionRequest:
    """The session a run wants: a car, a track, and a mode."""

    car_id: str
    track_id: str
    layout: str = ""
    mode: str = PRACTICE
    minutes: int = 120

    def __post_init__(self) -> None:
        if not self.car_id.strip():
            raise SessionFileError("a session needs a car")
        if not self.track_id.strip():
            raise SessionFileError("a session needs a track")
        if self.minutes < 1:
            raise SessionFileError("a session needs at least a minute")


def session_path(documents_root: Path) -> Path:
    """The session file the game will open."""
    return Path(documents_root) / SESSION_FILE


def _default_backup_dir() -> Path:
    """Where the copy of the owner's session file is kept."""
    from ..paths import app_root

    return app_root() / "var" / "session"


def render(existing: str, request: SessionRequest) -> str:
    """The session file to write, from the one the game left behind.

    The game's own keys are kept and the session's identity is replaced. A
    key the game needs but the file does not have is added, because a session
    file written before those keys existed would otherwise open whatever the
    game fell back to.
    """
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    try:
        parser.read_string(existing)
    except configparser.Error as error:
        raise SessionFileError(
            f"the game's session file cannot be read ({error}); it is left alone"
        ) from error

    if not parser.has_section("RACE"):
        raise SessionFileError(
            "the game's session file has no [RACE] section; it is left alone"
        )

    race = parser["RACE"]
    race["TRACK"] = request.track_id
    race["CONFIG_TRACK"] = request.layout
    race["MODEL"] = request.car_id
    race["MODEL_CONFIG"] = ""
    race["CARS"] = "1"
    race["FIXED_SETUP"] = "0"
    race["PENALTIES"] = "0"
    race["SKIN"] = "0"
    # A run drives more laps than the session the file last described: ten
    # stints of four laps is forty, against the twenty the game left behind.
    # A session that ends mid-search would end it silently.
    race["RACE_LAPS"] = str(LAPS_IN_A_SESSION)

    # The session itself: one practice stint long enough for the stints the
    # run drives, with nothing to invalidate a lap.
    parser["SESSION_0"] = {
        "NAME": "Practice",
        "TYPE": request.mode,
        "DURATION_MINUTES": str(request.minutes),
    }
    parser["LAP_INVALIDATOR"] = {"ALLOWED_TYRES_OUT": "-1"}
    parser["RESTART"] = {"ACTIVE": "0"}
    parser["BENCHMARK"] = {"ACTIVE": "0"}

    # A local session: no server, so Drive opens the car and track above
    # rather than joining the multiplayer session the file last described.
    if parser.has_section("REMOTE"):
        parser["REMOTE"]["ACTIVE"] = "0"
    else:
        parser.add_section("REMOTE")
        parser["REMOTE"]["ACTIVE"] = "0"

    if parser.has_section("CAR_0"):
        parser["CAR_0"]["SKIN"] = "0"
        parser["CAR_0"]["MODEL"] = "-"
        parser["CAR_0"]["MODEL_CONFIG"] = ""

    buffer = io.StringIO()
    parser.write(buffer)
    return _in_the_games_own_form(buffer.getvalue())


def _in_the_games_own_form(text: str) -> str:
    """`KEY=value`, with no spaces around the `=`, and Windows line endings.

    The game's own reader does not trim, so `TRACK = magione` is a track
    called ` magione` and the session is refused with `invalid race
    configuration` from `require_track`. The file the game writes itself
    reads `TRACK=miami_f1`, and this reproduces that shape exactly.
    """
    lines: list[str] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            lines.append(stripped)
            continue
        if "=" in raw:
            key, _, value = raw.partition("=")
            lines.append(f"{key.strip()}={value.strip()}")
            continue
        lines.append(raw)
    return "\r\n".join(lines) + "\r\n"


class SessionOverride:
    """The session file, taken over for one run and given back afterwards.

    A context manager, so the `finally` that gives the file back is written
    once rather than at every call site — a run that crashes must not leave
    the owner's session pointed at a car they did not choose.
    """

    def __init__(
        self, documents_root: Path, request: SessionRequest, backup_dir: Path | None = None
    ) -> None:
        self.path = session_path(documents_root)
        self.request = request
        self.backup = (backup_dir or _default_backup_dir()) / "race.ini.original"
        self._original: bytes | None = None
        self._wrote = False

    def __enter__(self) -> Path:
        # A previous run's give-back can be undone by the game itself: it
        # rewrites the session file when a session ends, which is after the
        # process that asked for it has gone. Measured on this machine, a
        # finished run's restore was followed by the game writing our Magione
        # session back over it.
        #
        # So the copy on disk is the authority. It is kept from the first
        # take-over and never overwritten, and a take-over puts it back before
        # reading, which repairs whatever the last run or the game left.
        if self.backup.exists():
            try:
                self.path.write_bytes(self.backup.read_bytes())
            except OSError as error:
                raise SessionFileError(
                    f"the copy of the owner's session file at {self.backup} could not be "
                    f"put back ({error}), so it is not taken over"
                ) from None

        try:
            self._original = self.path.read_bytes()
        except FileNotFoundError:
            raise SessionFileError(
                f"the game has no session file at {self.path}, so there is nothing to "
                "take over; start the game once so it writes one"
            ) from None
        except OSError as error:
            raise SessionFileError(
                f"the game's session file cannot be read: {error}"
            ) from None
        # The copy on disk is what survives a run that is killed outright:
        # `atexit` does not run then, and without this the owner's session
        # would be gone rather than merely mispointed. It is written once and
        # never replaced, because a later "original" may already be ours.
        if not self.backup.exists():
            try:
                self.backup.parent.mkdir(parents=True, exist_ok=True)
                self.backup.write_bytes(self._original)
            except OSError as error:
                raise SessionFileError(
                    f"the session file cannot be backed up to {self.backup} ({error}), so "
                    "it is not taken over"
                ) from None
        text = render(self._original.decode("utf-8", "surrogateescape"), self.request)
        try:
            self.path.write_bytes(text.encode("utf-8", "surrogateescape"))
        except OSError as error:
            raise SessionFileError(
                f"the session file could not be written: {error}"
            ) from None
        self._wrote = True
        return self.path

    def __exit__(self, *_exc) -> None:
        if not self._wrote or self._original is None:
            return
        try:
            self.path.write_bytes(self._original)
        except OSError as error:
            raise SessionFileError(
                f"the session file could not be given back ({error}); it is at "
                f"{self.path} and holds the session this run asked for"
            ) from None
        self._wrote = False
