from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.catalog import Catalog
from acautotune.paths import discover

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


def test_catalog_loads_cars_and_tracks() -> None:
    paths = discover()
    cat = Catalog.load(paths.install_root)
    assert len(cat.cars) >= 90
    assert len(cat.tracks) >= 20
    assert all(c.id and c.name for c in cat.cars)
    assert all(t.id and t.name for t in cat.tracks)


def test_catalog_aligns_names_without_ks_prefix() -> None:
    paths = discover()
    cat = Catalog.load(paths.install_root)
    for car in cat.cars:
        assert not car.name.lower().startswith("ks_"), f"{car.id} has unaligned name {car.name}"
    for track in cat.tracks:
        assert not track.name.lower().startswith("ks_"), f"{track.id} has unaligned name {track.name}"

    bmw = cat.cars_by_id.get("bmw_z4_gt3")
    assert bmw is not None and bmw.name == "BMW Z4 GT3"

    barcelona = cat.tracks_by_id.get("ks_barcelona")
    assert barcelona is not None and barcelona.name == "Barcelona GP"

    magione = cat.tracks_by_id.get("magione")
    assert magione is not None and magione.name == "Magione"


def test_catalog_sorts_by_aligned_display_name() -> None:
    paths = discover()
    cat = Catalog.load(paths.install_root)
    car_names = [c.name.lower() for c in cat.cars]
    track_names = [t.name.lower() for t in cat.tracks]
    assert car_names == sorted(car_names)
    assert track_names == sorted(track_names)


def test_catalog_resolves_identifiers_and_names() -> None:
    paths = discover()
    cat = Catalog.load(paths.install_root)

    assert cat.resolve_car("bmw_z4_gt3") == "bmw_z4_gt3"
    assert cat.resolve_car("alfa_romeo_4c") == "ks_alfa_romeo_4c"
    assert cat.resolve_car("BMW Z4 GT3") == "bmw_z4_gt3"

    assert cat.resolve_track("magione") == "magione"
    assert cat.resolve_track("barcelona") == "ks_barcelona"
    assert cat.resolve_track("Barcelona GP") == "ks_barcelona"

    assert cat.resolve_car("nonexistent_unknown_car") is None
    assert cat.resolve_track("nonexistent_unknown_track") is None
