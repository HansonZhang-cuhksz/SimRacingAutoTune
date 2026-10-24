"""Tests for the packed car data archive reader."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from acautotune.ac.acd import AcdError, packing_key

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")


def test_key_matches_the_reference_implementation() -> None:
    """The key derivation is reproduced from a known archive.

    The vector is the one the reference implementation of these formats
    validated against a real `data.acd`; if this drifts, every archive this
    tool opens becomes noise that looks like text.
    """
    assert packing_key("testcar") == "246-6-113-1-206-27-55-115"


def test_key_depends_on_the_folder_name() -> None:
    assert packing_key("bmw_z4_gt3") != packing_key("bmw_z4_gt4")


def test_key_is_stable_for_the_same_name() -> None:
    assert packing_key("ks_mazda_miata") == packing_key("ks_mazda_miata")


def _build_archive(key: str, name: str, payload: bytes) -> bytes:
    """Build an archive the same way the game does, for testing."""
    key_bytes = [ord(c) for c in key]
    out = bytearray()
    out += struct.pack("<I", len(name))
    out += name.encode("utf-8")
    out += struct.pack("<I", len(payload))
    for index, byte in enumerate(payload):
        out += struct.pack("<I", (byte + key_bytes[index % len(key_bytes)]) & 0xFFFFFFFF)
    return bytes(out)


def test_round_trip_through_a_synthetic_archive() -> None:
    from acautotune.ac.acd import AcdArchive

    key = packing_key("testcar")
    payload = b"[HEADER]\nVERSION=1\n[FRONT]\nPRESSURE_IDEAL=21.5\n"
    archive = AcdArchive(bytes(_build_archive(key, "tyres.ini", payload)), key)

    assert archive.names() == ("tyres.ini",)
    assert archive.read_text("tyres.ini") == payload.decode("utf-8")
    assert archive.read("missing.ini") is None


def test_entries_are_listed_in_stored_order() -> None:
    from acautotune.ac.acd import AcdArchive

    key = packing_key("testcar")
    blob = (
        _build_archive(key, "aero.ini", b"[HEADER]\n")
        + _build_archive(key, "setup.ini", b"[PRESSURE_LF]\n")
        + _build_archive(key, "tyres.ini", b"[HEADER]\n")
    )
    archive = AcdArchive(blob, key)
    assert archive.names() == ("aero.ini", "setup.ini", "tyres.ini")


def test_a_wrong_key_does_not_silently_return_plausible_text() -> None:
    """A wrong key produces noise, and noise must not look like an INI file."""
    from acautotune.ac.acd import AcdArchive

    key = packing_key("testcar")
    payload = b"[HEADER]\nVERSION=1\n[FRONT]\nPRESSURE_IDEAL=21.5\n"
    archive = AcdArchive(bytes(_build_archive(key, "tyres.ini", payload)), "999-1-1-1-1-1-1-1")
    with pytest.raises(AcdError):
        archive.read_text("tyres.ini")


@pytest.mark.slow
@pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars").is_dir(), reason="Assetto Corsa is not installed"
)
def test_reads_a_real_car_from_the_installed_game() -> None:
    from acautotune.ac.acd import AcdArchive

    car = "bmw_z4_gt3"
    archive = AcdArchive.from_file(AC_ROOT / "content" / "cars" / car / "data.acd", car)

    assert len(archive.names()) > 20
    setup = archive.read_text("setup.ini")
    assert setup is not None
    assert "[WING_2]" in setup
    assert "[ARB_FRONT]" in setup
