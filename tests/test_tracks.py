"""Tests for reading Assetto Corsa track data."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from acautotune.ac.tracks import (
    AiLineError,
    TrackDataError,
    list_layouts,
    list_tracks,
    read_track,
)

INSTALL_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _install(tmp_path: Path) -> Path:
    install = tmp_path / "assettocorsa"
    (install / "content" / "tracks").mkdir(parents=True)
    return install


def _ai_bytes(
    version: int = 7,
    points: tuple[tuple[float, float, float, float, int], ...] = ((1.0, 2.0, 3.0, 0.0, 0),),
    trailing: bytes = b"",
) -> bytes:
    """Build a synthetic ``fast_lane.ai`` payload."""
    buffer = bytearray(struct.pack("<iiii", version, len(points), 0, 0))
    for x, y, z, metres, index in points:
        buffer += struct.pack("<ffffI", x, y, z, metres, index)
    buffer += trailing
    return bytes(buffer)


SECTIONS_INI = """; corner names and bounds
[SECTION_0]
IN=0.900
OUT=0.100
TEXT=Main Straight

[SECTION_1]
IN=0.150
OUT=0.250
TEXT=Prima Variante
"""

DRS_INI = """[ZONE_0]
DETECTION=0.880
START=0.029
END=0.152
"""

MAP_INI = """[PARAMETERS]
WIDTH=927.422
HEIGHT=1575.82
MARGIN=20
SCALE_FACTOR=1.4
MAX_SIZE=1600
X_OFFSET=232.866
Z_OFFSET=1297.7
DRAWING_SIZE=10
"""


def test_sections_are_read_with_wrapping_length(tmp_path: Path) -> None:
    install = _install(tmp_path)
    _write(install / "content" / "tracks" / "monza" / "data" / "sections.ini", SECTIONS_INI)

    track = read_track(install, "monza")

    assert [section.name for section in track.sections] == ["Main Straight", "Prima Variante"]
    wrapping, plain = track.sections
    assert wrapping.start == 0.900
    assert wrapping.end == 0.100
    # A section that wraps runs from its start through 1.0 and on to its end.
    assert wrapping.length == pytest.approx(0.2)
    assert plain.length == pytest.approx(0.1)


def test_section_at_finds_a_wrapping_section(tmp_path: Path) -> None:
    install = _install(tmp_path)
    _write(install / "content" / "tracks" / "monza" / "data" / "sections.ini", SECTIONS_INI)

    track = read_track(install, "monza")

    assert track.section_at(0.95).name == "Main Straight"
    assert track.section_at(0.05).name == "Main Straight"
    assert track.section_at(0.20).name == "Prima Variante"
    assert track.section_at(0.50) is None


def test_drs_zones_are_read(tmp_path: Path) -> None:
    install = _install(tmp_path)
    _write(install / "content" / "tracks" / "monza" / "data" / "drs_zones.ini", DRS_INI)

    track = read_track(install, "monza")

    assert len(track.drs) == 1
    zone = track.drs[0]
    assert zone.detection == pytest.approx(0.880)
    assert zone.start == pytest.approx(0.029)
    assert zone.end == pytest.approx(0.152)


def test_map_alignment_is_read(tmp_path: Path) -> None:
    install = _install(tmp_path)
    _write(install / "content" / "tracks" / "monza" / "data" / "map.ini", MAP_INI)

    track = read_track(install, "monza")

    alignment = track.alignment
    assert alignment is not None
    assert alignment.width == pytest.approx(927.422)
    assert alignment.height == pytest.approx(1575.82)
    assert alignment.margin == pytest.approx(20.0)
    assert alignment.scale_factor == pytest.approx(1.4)
    assert alignment.max_size == pytest.approx(1600.0)
    assert alignment.x_offset == pytest.approx(232.866)
    assert alignment.z_offset == pytest.approx(1297.7)
    assert alignment.drawing_size == pytest.approx(10.0)


def test_map_alignment_tolerates_a_missing_max_size(tmp_path: Path) -> None:
    # Most shipped tracks do not write MAX_SIZE at all, so it must not be fatal.
    install = _install(tmp_path)
    _write(
        install / "content" / "tracks" / "monza" / "data" / "map.ini",
        "[PARAMETERS]\nWIDTH=927.422\nHEIGHT=1575.82\nMARGIN=20\n"
        "SCALE_FACTOR=1.4\nX_OFFSET=232.866\nZ_OFFSET=1297.7\nDRAWING_SIZE=10\n",
    )

    track = read_track(install, "monza")

    assert track.alignment is not None
    assert track.alignment.max_size == pytest.approx(0.0)


def test_map_alignment_reports_a_broken_file(tmp_path: Path) -> None:
    install = _install(tmp_path)
    _write(
        install / "content" / "tracks" / "monza" / "data" / "map.ini",
        "[PARAMETERS]\nWIDTH=not-a-number\n",
    )

    with pytest.raises(TrackDataError, match="not-a-number"):
        read_track(install, "monza")


def test_ai_line_is_decoded(tmp_path: Path) -> None:
    install = _install(tmp_path)
    ai_path = install / "content" / "tracks" / "monza" / "ai" / "fast_lane.ai"
    ai_path.parent.mkdir(parents=True, exist_ok=True)
    ai_path.write_bytes(
        _ai_bytes(
            points=(
                (-206.7, -11.27, 335.0, 0.0, 0),
                (-206.8, -11.26, 333.6, 1.4339, 1),
                (-206.9, -11.25, 332.2, 2.8678, 2),
            ),
            trailing=b"\x00" * 32,
        )
    )

    track = read_track(install, "monza")

    line = track.ai_line
    assert line is not None
    assert line.version == 7
    assert len(line.points) == 3
    assert line.points[0].x == pytest.approx(-206.7)
    assert line.points[0].y == pytest.approx(-11.27)
    assert line.points[0].z == pytest.approx(335.0)
    assert line.points[0].metres == pytest.approx(0.0)
    assert line.points[0].index == 0
    assert line.points[1].metres == pytest.approx(1.4339)
    assert line.points[1].index == 1
    assert line.length_m == pytest.approx(2.8678)
    # The undecoded block is reported, not guessed at.
    assert line.trailing_offset == 16 + 3 * 20
    assert line.trailing_length == 32


def test_ai_line_refuses_an_unknown_version(tmp_path: Path) -> None:
    install = _install(tmp_path)
    ai_path = install / "content" / "tracks" / "monza" / "ai" / "fast_lane.ai"
    ai_path.parent.mkdir(parents=True, exist_ok=True)
    ai_path.write_bytes(_ai_bytes(version=6))

    with pytest.raises(AiLineError, match="version 6"):
        read_track(install, "monza")


def test_ai_line_refuses_a_truncated_file(tmp_path: Path) -> None:
    install = _install(tmp_path)
    ai_path = install / "content" / "tracks" / "monza" / "ai" / "fast_lane.ai"
    ai_path.parent.mkdir(parents=True, exist_ok=True)
    ai_path.write_bytes(_ai_bytes(points=((0.0, 0.0, 0.0, 0.0, 0),) * 10)[:40])

    with pytest.raises(AiLineError, match="points"):
        read_track(install, "monza")


def test_layout_overrides_the_track_folder_and_inherits_the_rest(tmp_path: Path) -> None:
    install = _install(tmp_path)
    track_dir = install / "content" / "tracks" / "miami_f1"
    _write(
        track_dir / "data" / "sections.ini",
        "[SECTION_0]\nIN=0.0\nOUT=0.1\nTEXT=Parent\n",
    )
    _write(
        track_dir / "layout_f1_2026" / "data" / "sections.ini",
        "[SECTION_0]\nIN=0.0\nOUT=0.1\nTEXT=Layout\n",
    )
    _write(track_dir / "data" / "map.ini", MAP_INI)

    layout_track = read_track(install, "miami_f1", "layout_f1_2026")
    parent_track = read_track(install, "miami_f1")

    assert layout_track.sections[0].name == "Layout"
    assert parent_track.sections[0].name == "Parent"
    # map.ini only exists in the parent folder, so the layout inherits it.
    assert layout_track.alignment is not None
    assert layout_track.layout_id == "layout_f1_2026"
    assert layout_track.root == track_dir / "layout_f1_2026"


def test_missing_track_is_empty_rather_than_an_error(tmp_path: Path) -> None:
    install = _install(tmp_path)

    track = read_track(install, "does_not_exist")

    assert track.track_id == "does_not_exist"
    assert track.sections == ()
    assert track.drs == ()
    assert track.alignment is None
    assert track.ai_line is None
    assert track.outline_path is None


def test_tracks_and_layouts_are_listed(tmp_path: Path) -> None:
    install = _install(tmp_path)
    tracks_root = install / "content" / "tracks"
    (tracks_root / "monza" / "data").mkdir(parents=True)
    (tracks_root / "monza" / "ai").mkdir(parents=True)
    (tracks_root / "monza" / "ui").mkdir(parents=True)
    (tracks_root / "miami_f1" / "layout_f1_2026" / "data").mkdir(parents=True)

    assert list_tracks(install) == ["miami_f1", "monza"]
    assert list_layouts(install, "monza") == []
    assert list_layouts(install, "miami_f1") == ["layout_f1_2026"]
    assert list_layouts(install, "does_not_exist") == []


@pytest.mark.slow
def test_reads_the_real_monza_track() -> None:
    if not INSTALL_ROOT.is_dir():
        pytest.skip(f"Assetto Corsa install not found at {INSTALL_ROOT}")

    track = read_track(INSTALL_ROOT, "monza")

    line = track.ai_line
    assert line is not None
    assert line.version == 7
    assert len(line.points) == 3750

    first = line.points[0]
    assert first.x == pytest.approx(-206.7, abs=0.5)
    assert first.metres == pytest.approx(0.0)
    assert first.index == 0

    # The layout of the file is x, y, z, metres, index per 20 byte record. The
    # second point decodes to 1.5542 m (0x3FC6EFF3) and the whole line ends at
    # 5757.20 m, which is Monza's ~5.79 km length, so the file is consistent
    # with itself; the 1.4339 m quoted in the brief does not match the bytes.
    second = line.points[1]
    assert second.metres == pytest.approx(1.5541976690292358, abs=0.01)
    assert second.index == 1
    assert line.length_m == pytest.approx(5757.1958, abs=0.01)

    assert line.trailing_offset == 16 + 3750 * 20
    assert line.trailing_length == 2799720 - (16 + 3750 * 20)

    section = track.section_at(0.05)
    assert section is not None
    assert section.name == "Rettifilo Partenza"

    alignment = track.alignment
    assert alignment is not None
    assert alignment.width == pytest.approx(927.422)
