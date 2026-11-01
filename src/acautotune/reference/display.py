"""The game's display settings, reduced for a run and given back afterwards.

A run drives the car for an hour and does not need the picture. The owner
said so: the game is run windowed, at the smallest resolution and the lowest
quality, so that it asks less of the machine while the program is measuring.
After the run the owner's fullscreen mode, quality, resolution and framerate
limit are put back.

Two things are careful about.

**The file is the user's own.** The settings live in the user's `cfg/video.ini`
in the Documents folder, not in the game's install, so changing them is a
change to the owner's copy and not a change to the game. The original bytes
are kept in a copy under `var/`, written once and never replaced, and the
file is put back byte for byte: the owner's file is the owner's file.

**The framerate limit is left alone when the run measures the car.** The
bridge writes one row of telemetry per rendered frame, so a low framerate
limit makes the measurement coarse -- and in Assetto Corsa the simulation
runs at the frame rate. A run that drives the car and reads its behaviour
therefore keeps the framerate limit the owner has; a run that only wants the
game to use less may have it lowered, and says so.

What is reduced, and why it does not touch the car:

* the fullscreen mode: the game draws in a window, which costs less;
* the resolution: fewer pixels to draw;
* the quality: no anti-aliasing, no shadows, no post-processing, no mirrors,
  no cubemap faces. The car's behaviour does not depend on any of them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..paths import AcPaths

#: The file the game's display settings live in, in the user's own folder.
VIDEO_FILE = "video.ini"

#: Where the owner's copy of the file is kept, so that a run that is killed
#: cannot lose it.
BACKUP_FOLDER = Path("var") / "display"

#: The resolution the game is reduced to. Small enough to cost almost
#: nothing to draw, large enough that the game's own interface still fits.
REDUCED_WIDTH = 640
REDUCED_HEIGHT = 360

#: The framerate limit a run that does not measure the car may use, in
#: milliseconds between frames. A hundred milliseconds is ten frames a
#: second, which is enough for a picture and little enough for a machine.
REDUCED_FPS_CAP_MS = 100

#: The settings the reduced display is made of: section, key, value.
#:
#: Each one is a number or a switch that the game reads at startup and that
#: has no bearing on how the car behaves.
REDUCED: tuple[tuple[str, str, str], ...] = (
    ("VIDEO", "FULLSCREEN", "0"),
    ("VIDEO", "WIDTH", str(REDUCED_WIDTH)),
    ("VIDEO", "HEIGHT", str(REDUCED_HEIGHT)),
    ("VIDEO", "AAQUALITY", "0"),
    ("VIDEO", "AASAMPLES", "1"),
    ("VIDEO", "ANISOTROPIC", "0"),
    ("VIDEO", "SHADOW_MAP_SIZE", "-1"),
    ("VIDEO", "VSYNC", "0"),
    ("ASSETTOCORSA", "WORLD_DETAIL", "0"),
    ("EFFECTS", "FXAA", "0"),
    ("EFFECTS", "MOTION_BLUR", "0"),
    ("EFFECTS", "SMOKE", "0"),
    ("EFFECTS", "RENDER_SMOKE_IN_MIRROR", "0"),
    ("POST_PROCESS", "ENABLED", "0"),
    ("POST_PROCESS", "QUALITY", "0"),
    ("POST_PROCESS", "DOF", "0"),
    ("POST_PROCESS", "GLARE", "0"),
    ("POST_PROCESS", "HEAT_SHIMMER", "0"),
    ("POST_PROCESS", "RAYS_OF_GOD", "0"),
    ("MIRROR", "HQ", "0"),
    ("MIRROR", "SIZE", "128"),
    ("CUBEMAP", "FACES_PER_FRAME", "0"),
    ("CUBEMAP", "FARPLANE", "0"),
    ("CUBEMAP", "SIZE", "0"),
)


class DisplayError(RuntimeError):
    """Raised when the display settings cannot be reduced or given back."""


def _backup_root() -> Path:
    """Where the owner's copy of the file is kept."""
    return Path(__file__).resolve().parents[3] / BACKUP_FOLDER


@dataclass
class ReducedDisplay:
    """The owner's display, reduced for a run and put back afterwards.

    Use it as a context manager: the reduction is in force inside the block
    and the owner's file is back when the block ends, whether the run
    finished or failed.
    """

    paths: AcPaths
    #: Whether the framerate limit may be lowered. A run that measures the
    #: car leaves it alone, because the bridge writes one row per rendered
    #: frame and the simulation runs at the frame rate.
    cap_framerate: bool = False
    #: The bytes the owner's file had before anything was changed.
    original: bytes | None = field(default=None, init=False)
    #: The copy of the owner's file on disk.
    backup: Path | None = field(default=None, init=False)
    #: Whether the reduction was applied.
    reduced: bool = field(default=False, init=False)
    #: Whether the file was put back.
    restored: bool = field(default=False, init=False)

    @property
    def path(self) -> Path | None:
        """The user's own file where the settings live.

        None when there is no Documents folder to look in, which is a machine
        with nothing to reduce and nothing to put back.
        """
        documents = getattr(self.paths, "documents_root", None)
        if documents is None:
            return None
        return Path(documents) / "cfg" / VIDEO_FILE

    def __enter__(self) -> ReducedDisplay:
        self.apply()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.restore()

    def apply(self) -> bool:
        """Reduce the display, keeping the owner's file.

        Returns whether the reduction was made: a machine with no
        `cfg/video.ini` has nothing to reduce and nothing to put back.
        """
        path = self.path
        if path is None:
            self.original = None
            return False
        try:
            original = path.read_bytes()
        except OSError:
            self.original = None
            return False
        self.original = original
        self.backup = self._keep_a_copy(original)
        try:
            path.write_bytes(self._reduced_text(original))
        except OSError as error:
            raise DisplayError(
                f"the display settings at {path} could not be written ({error}); "
                "the run continues with the owner's display as it is"
            ) from error
        self.reduced = True
        return True

    def restore(self) -> bool:
        """Put the owner's file back, byte for byte.

        The game writes its own settings when it closes, so the file is put
        back and the copy on disk is kept: a later run puts it back again if
        the game wrote over it.
        """
        if self.original is None:
            return False
        path = self.path
        if path is None:
            return False
        try:
            path.write_bytes(self.original)
        except OSError as error:
            raise DisplayError(
                f"the owner's display settings at {path} could not be put back "
                f"({error}); the copy is at {self.backup}"
            ) from error
        self.restored = True
        return True

    def restore_a_later_run_would_have_left(self) -> bool:
        """Put the owner's file back when a game wrote over it.

        The game writes its own settings when it closes, so a run that ends
        while the game is up may find the reduced settings on disk again.
        The copy kept under `var/` is the authority, and a run puts it back
        before it starts.
        """
        backup = self._backup_path()
        path = self.path
        if backup is None or path is None or not backup.is_file():
            return False
        try:
            original = backup.read_bytes()
        except OSError:
            return False
        try:
            if path.read_bytes() == original:
                return False
            path.write_bytes(original)
        except OSError:
            return False
        self.original = original
        self.restored = True
        return True

    def describe(self) -> str:
        """One line saying what the run did to the display."""
        if not self.reduced:
            return "the display was left as it is: there is no settings file to reduce"
        if self.cap_framerate:
            return (
                f"the game was run windowed at {REDUCED_WIDTH}x{REDUCED_HEIGHT} with "
                f"the lowest quality and a {REDUCED_FPS_CAP_MS} ms framerate limit; "
                "the owner's settings are put back when the run ends"
            )
        return (
            f"the game was run windowed at {REDUCED_WIDTH}x{REDUCED_HEIGHT} with "
            "the lowest quality; the framerate limit was left alone, because the "
            "bridge writes one row of telemetry per rendered frame and the "
            "simulation runs at the frame rate. The owner's settings are put back "
            "when the run ends"
        )

    # -- underneath -------------------------------------------------------

    def _backup_path(self) -> Path | None:
        if self.backup is not None:
            return self.backup
        return _backup_root() / VIDEO_FILE

    def _keep_a_copy(self, original: bytes) -> Path:
        """The owner's file, kept once and never replaced.

        The same rule the session file follows: the first copy is the
        owner's, and a later copy may already be the program's. A copy that
        cannot be written is a reason not to reduce the display at all: the
        run would have no way of putting the owner's file back.
        """
        backup = self._backup_path()
        assert backup is not None
        try:
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                backup.write_bytes(original)
        except OSError as error:
            raise DisplayError(
                f"the owner's display settings could not be copied to {backup} "
                f"({error}); the display is left as it is"
            ) from error
        return backup

    def _reduced_text(self, original: bytes) -> bytes:
        """The file with the reduced settings in it.

        The game reads `KEY=value` with Windows line endings, and reads the
        file as it is: the shape of the file is kept and only the values
        named are changed. A setting the file does not carry is added to its
        section, because a setting the file does not carry is one the game
        has at its own default, and the default is what is being reduced.
        """
        text = original.decode("utf-8", "surrogateescape")
        lines = text.split("\r\n")
        wanted = self._wanted()

        # Where each section is, and which line carries each key in it.
        sections: dict[str, list[int]] = {}
        section = ""
        keys: dict[tuple[str, str], int] = {}
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                section = stripped[1:-1].strip().upper()
                sections.setdefault(section, [])
                continue
            if "=" not in stripped or not section:
                continue
            key = stripped.split("=", 1)[0].strip().upper()
            keys[(section, key)] = index
            sections[section].append(index)

        for wanted_section, wanted_key, value in wanted:
            where = keys.get((wanted_section, wanted_key))
            if where is not None:
                lines[where] = f"{wanted_key}={value}"
                continue
            block = sections.get(wanted_section)
            if block:
                # At the end of the section, before the blank line that
                # follows it.
                insert_at = block[-1] + 1
                while insert_at < len(lines) and lines[insert_at].strip() == "":
                    insert_at += 1
                lines.insert(insert_at, f"{wanted_key}={value}")
                sections = {}
                keys = {}
                section = ""
                for index, line in enumerate(lines):
                    stripped = line.strip()
                    if stripped.startswith("[") and stripped.endswith("]"):
                        section = stripped[1:-1].strip().upper()
                        sections.setdefault(section, [])
                        continue
                    if "=" not in stripped or not section:
                        continue
                    key = stripped.split("=", 1)[0].strip().upper()
                    keys[(section, key)] = index
                    sections[section].append(index)
                continue
            # The section itself is not in the file: it is added at the end.
            lines.extend(["", f"[{wanted_section}]", f"{wanted_key}={value}"])

        body = "\r\n".join(lines)
        if not body.endswith("\r\n"):
            body += "\r\n"
        return body.encode("utf-8", "surrogateescape")

    def _wanted(self) -> tuple[tuple[str, str, str], ...]:
        """The settings to write, with the framerate limit when it is allowed."""
        wanted = list(REDUCED)
        if self.cap_framerate:
            wanted.append(("VIDEO", "FPS_CAP_MS", str(REDUCED_FPS_CAP_MS)))
        return tuple(wanted)
