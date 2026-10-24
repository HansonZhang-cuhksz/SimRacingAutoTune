"""Readers for the data files Assetto Corsa ships with every track.

A track lives in ``content/tracks/<track_id>/`` inside the game install. Tracks
that offer more than one layout keep each layout in a subfolder
``<track_id>/<layout_id>/``; a layout folder takes precedence over the parent
track folder for every file below it, so a layout only has to carry the files
that actually differ.

Four kinds of file are read here, all of them written by the game itself:

* ``data/sections.ini`` - named corner sections, as fractions of a lap.
* ``data/drs_zones.ini`` - DRS detection and activation windows.
* ``data/map.ini`` - the transform that puts world coordinates onto the map image.
* ``ai/fast_lane.ai``  - the AI racing line, a binary file.

Everything is expressed in the game's own terms (lap fractions, world metres)
so that a later diagnosis can be traced back to what the car actually did.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "AI_LINE_VERSION",
    "AiLine",
    "AiLineError",
    "DrsZone",
    "LinePoint",
    "MapAlignment",
    "TrackData",
    "TrackDataError",
    "TrackSection",
    "list_layouts",
    "list_tracks",
    "read_track",
]

#: The only AI racing-line file version this project knows how to decode.
AI_LINE_VERSION = 7

# Header of an .ai file: version, point count, then two reserved words that are
# zero in every file the game has shipped.
_AI_HEADER = struct.Struct("<iiii")

# One racing-line point: world x, world y, world z, distance along the line in
# metres, and the point index. The index is a 32 bit integer, not a float: the
# bytes are 01 00 00 00, which read as a float would be a denormal.
_AI_POINT = struct.Struct("<ffffI")


class TrackDataError(Exception):
    """Raised when a track data file exists but cannot be understood."""


class AiLineError(TrackDataError):
    """Raised when an AI racing-line file is not in the layout we expect."""


@dataclass(frozen=True)
class LinePoint:
    """One sample of the AI racing line in world coordinates.

    ``metres`` is the distance travelled along the line to reach the point,
    which is what turns a raw position into a point on the lap.
    """

    x: float
    y: float
    z: float
    metres: float
    index: int


@dataclass(frozen=True)
class TrackSection:
    """A named stretch of the lap, expressed as fractions of a lap.

    The game splits the straights that cross the start line into two sections,
    so a section may wrap: ``start`` greater than ``end`` means the section
    runs from ``start`` through 1.0 and then continues from 0.0 up to ``end``.
    """

    name: str
    start: float
    end: float

    @property
    def length(self) -> float:
        """Length of the section as a fraction of the lap, wrap included."""
        if self.end >= self.start:
            return self.end - self.start
        return (1.0 - self.start) + self.end


@dataclass(frozen=True)
class DrsZone:
    """A DRS window, expressed as fractions of a lap.

    ``detection`` is where the driver has to be flat-out for the game to arm
    the zone; ``start`` and ``end`` are where the wing actually opens.
    """

    detection: float
    start: float
    end: float


@dataclass(frozen=True)
class MapAlignment:
    """The transform that maps world coordinates onto the track map image.

    ``max_size`` and ``drawing_size`` are written as integers by the game but
    are kept as floats so that a caller never has to care.
    """

    width: float
    height: float
    margin: float
    scale_factor: float
    max_size: float
    x_offset: float
    z_offset: float
    drawing_size: float


@dataclass(frozen=True)
class AiLine:
    """The AI racing line decoded from an ``.ai`` file.

    ``trailing_offset`` and ``trailing_length`` describe the block that follows
    the points. That block is understood to carry road width and track
    boundaries, but this project has not decoded it, so it is only reported -
    never guessed at.
    """

    version: int
    points: tuple[LinePoint, ...]
    trailing_offset: int
    trailing_length: int

    @property
    def length_m(self) -> float:
        """Length of the racing line in metres, taken from the final point."""
        if not self.points:
            return 0.0
        return self.points[-1].metres


@dataclass(frozen=True)
class TrackData:
    """Everything this project reads from one track layout.

    ``root`` is the folder the data was read from: the layout folder when a
    layout was resolved, otherwise the track folder. Missing files are not an
    error - they simply leave the corresponding field empty.
    """

    track_id: str
    layout_id: str
    root: Path
    sections: tuple[TrackSection, ...]
    drs: tuple[DrsZone, ...]
    alignment: MapAlignment | None
    ai_line: AiLine | None
    outline_path: Path | None

    def section_at(self, progress: float) -> TrackSection | None:
        """Return the section containing a normalised lap fraction.

        ``progress`` is a fraction of a lap in ``[0, 1]``. A section that wraps
        the start line matches on both sides of it, which is how the two halves
        of the main straight are found. ``None`` means the fraction falls
        outside every declared section.
        """
        if progress < 0.0 or progress > 1.0:
            progress %= 1.0
        for section in self.sections:
            if section.start <= section.end:
                if section.start <= progress <= section.end:
                    return section
            elif progress >= section.start or progress <= section.end:
                return section
        return None


def list_tracks(install_root: Path) -> list[str]:
    """Return the sorted track ids found in the install."""
    tracks_root = Path(install_root) / "content" / "tracks"
    if not tracks_root.is_dir():
        return []
    return sorted(entry.name for entry in tracks_root.iterdir() if entry.is_dir())


def list_layouts(install_root: Path, track_id: str) -> list[str]:
    """Return the sorted layout ids of one track.

    A layout is a subfolder of the track that carries track content, which in
    practice means it has a ``data`` or an ``ai`` folder. The standard asset
    folders (``ui``, ``skins``, ``common``, ``extension``) are not layouts.
    """
    track_dir = Path(install_root) / "content" / "tracks" / track_id
    if not track_dir.is_dir():
        return []
    layouts = [
        entry.name
        for entry in track_dir.iterdir()
        if entry.is_dir() and ((entry / "data").is_dir() or (entry / "ai").is_dir())
    ]
    return sorted(layouts)


def read_track(install_root: Path, track_id: str, layout_id: str = "") -> TrackData:
    """Read one track layout out of the game install.

    The layout folder is resolved first and the parent track folder is used for
    any file the layout does not provide. A file that is not there at all is
    not an error: it leaves the matching field empty. A track that does not
    exist yields an empty :class:`TrackData` rather than an exception, because
    a missing track is a fact about the install, not a failure to parse.

    A file that *is* there but cannot be decoded does raise, because silently
    returning nothing would hide the fact that the data is missing.
    """
    tracks_root = Path(install_root) / "content" / "tracks"
    track_dir = tracks_root / track_id

    layout_dir: Path | None = None
    if layout_id:
        candidate = track_dir / layout_id
        if candidate.is_dir():
            layout_dir = candidate

    root = layout_dir if layout_dir is not None else track_dir

    sections: tuple[TrackSection, ...] = ()
    drs: tuple[DrsZone, ...] = ()
    alignment: MapAlignment | None = None
    ai_line: AiLine | None = None
    outline_path: Path | None = None

    sections_path = _resolve(layout_dir, track_dir, "data", "sections.ini")
    if sections_path is not None:
        sections = _read_sections(sections_path)

    drs_path = _resolve(layout_dir, track_dir, "data", "drs_zones.ini")
    if drs_path is not None:
        drs = _read_drs_zones(drs_path)

    map_path = _resolve(layout_dir, track_dir, "data", "map.ini")
    if map_path is not None:
        alignment = _read_map_alignment(map_path)

    ai_path = _resolve(layout_dir, track_dir, "ai", "fast_lane.ai")
    if ai_path is not None:
        ai_line = _read_ai_line(ai_path)

    outline_path = _resolve(layout_dir, track_dir, "map.png")

    return TrackData(
        track_id=track_id,
        layout_id=layout_id if layout_dir is not None else "",
        root=root,
        sections=sections,
        drs=drs,
        alignment=alignment,
        ai_line=ai_line,
        outline_path=outline_path,
    )


def _resolve(layout_dir: Path | None, track_dir: Path, *parts: str) -> Path | None:
    """Return the first existing file for ``parts``, layout folder first."""
    if layout_dir is not None:
        candidate = layout_dir.joinpath(*parts)
        if candidate.is_file():
            return candidate
    candidate = track_dir.joinpath(*parts)
    return candidate if candidate.is_file() else None


def _parse_ini(path: Path) -> list[tuple[str, dict[str, str]]]:
    """Read an Assetto Corsa ``.ini`` file into ordered ``(section, values)`` pairs.

    The dialect is small: ``;`` starts a comment, ``[NAME]`` opens a block and
    ``KEY=VALUE`` sets a value. Blocks are kept separate rather than merged, so
    a file that repeats a section name is not collapsed into one - two corners
    that share a name stay two corners. Keys are upper-cased because the game
    is inconsistent about the case it writes them in.
    """
    text = path.read_text(encoding="utf-8", errors="replace")
    blocks: list[tuple[str, dict[str, str]]] = []
    current: dict[str, str] | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = {}
            blocks.append((line[1:-1].strip(), current))
            continue
        key, separator, value = line.partition("=")
        if not separator:
            continue
        if current is None:
            # A value before any header still belongs to a block of its own.
            current = {}
            blocks.append(("", current))
        current[key.strip().upper()] = value.strip()

    return blocks


def _required_float(values: dict[str, str], key: str, path: Path, section: str) -> float:
    """Read a required float, failing loudly with the offending path."""
    raw = values.get(key)
    if raw is None:
        raise TrackDataError(f"{path}: section [{section}] is missing the {key} value")
    try:
        return float(raw)
    except ValueError as exc:
        raise TrackDataError(
            f"{path}: section [{section}] has a non-numeric {key} value {raw!r}"
        ) from exc


def _read_sections(path: Path) -> tuple[TrackSection, ...]:
    """Read the corner sections of a track."""
    sections: list[TrackSection] = []
    for name, values in _parse_ini(path):
        if "IN" not in values or "OUT" not in values:
            continue
        sections.append(
            TrackSection(
                name=values.get("TEXT", name),
                start=_required_float(values, "IN", path, name),
                end=_required_float(values, "OUT", path, name),
            )
        )
    return tuple(sections)


def _read_drs_zones(path: Path) -> tuple[DrsZone, ...]:
    """Read the DRS windows of a track."""
    zones: list[DrsZone] = []
    for name, values in _parse_ini(path):
        if "START" not in values or "END" not in values:
            continue
        detection = values.get("DETECTION")
        zones.append(
            DrsZone(
                detection=float(detection) if detection is not None else 0.0,
                start=_required_float(values, "START", path, name),
                end=_required_float(values, "END", path, name),
            )
        )
    return tuple(zones)


def _read_map_alignment(path: Path) -> MapAlignment | None:
    """Read the world-to-map alignment of a track.

    ``MAX_SIZE`` is absent from most shipped tracks - only six of the 41 that
    carry a map.ini in Assetto Corsa 1.16.4 have it - so it defaults to zero
    instead of failing the whole read.
    """
    blocks = _parse_ini(path)
    chosen: tuple[str, dict[str, str]] | None = None
    for name, values in blocks:
        if name.upper() == "PARAMETERS":
            chosen = (name, values)
            break
    if chosen is None:
        for name, values in blocks:
            if "WIDTH" in values:
                chosen = (name, values)
                break
    if chosen is None:
        return None

    name, values = chosen
    max_size = values.get("MAX_SIZE")
    return MapAlignment(
        width=_required_float(values, "WIDTH", path, name),
        height=_required_float(values, "HEIGHT", path, name),
        margin=_required_float(values, "MARGIN", path, name),
        scale_factor=_required_float(values, "SCALE_FACTOR", path, name),
        max_size=float(max_size) if max_size is not None else 0.0,
        x_offset=_required_float(values, "X_OFFSET", path, name),
        z_offset=_required_float(values, "Z_OFFSET", path, name),
        drawing_size=_required_float(values, "DRAWING_SIZE", path, name),
    )


def _read_ai_line(path: Path) -> AiLine:
    """Decode an ``.ai`` racing-line file.

    The file opens with a 16 byte header (version, point count, two reserved
    words) followed by one 20 byte record per point. A file that claims a
    version we do not know, or that is shorter than its own point count
    demands, is refused rather than read as if it were intact - a racing line
    read from the wrong offset is worse than no racing line at all.
    """
    data = path.read_bytes()

    if len(data) < _AI_HEADER.size:
        raise AiLineError(f"{path}: file is {len(data)} bytes, too short to hold an AI line header")

    version, point_count, _reserved_a, _reserved_b = _AI_HEADER.unpack_from(data, 0)
    if version != AI_LINE_VERSION:
        raise AiLineError(
            f"{path}: AI line version {version} is not supported (expected {AI_LINE_VERSION})"
        )
    if point_count < 0:
        raise AiLineError(f"{path}: AI line declares a negative point count {point_count}")

    points_end = _AI_HEADER.size + point_count * _AI_POINT.size
    if len(data) < points_end:
        raise AiLineError(
            f"{path}: file is {len(data)} bytes but the declared {point_count} points "
            f"need {points_end} bytes"
        )

    points = []
    for index in range(point_count):
        x, y, z, metres, point_index = _AI_POINT.unpack_from(
            data, _AI_HEADER.size + index * _AI_POINT.size
        )
        points.append(LinePoint(x=x, y=y, z=z, metres=metres, index=point_index))

    # Everything past the points is the block that carries road width and
    # track boundaries. It is not decoded here; its extent is reported so a
    # future decoder can pick it up where this one stops.
    return AiLine(
        version=version,
        points=tuple(points),
        trailing_offset=points_end,
        trailing_length=len(data) - points_end,
    )
