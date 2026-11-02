from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .cars import list_cars_with_physics
from .tracks import list_tracks


@dataclass(frozen=True)
class CarEntry:
    id: str
    name: str
    brand: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"id": self.id, "name": self.name, "brand": self.brand}


@dataclass(frozen=True)
class TrackEntry:
    id: str
    name: str

    def as_dict(self) -> dict[str, str]:
        return {"id": self.id, "name": self.name}


def _clean_car_name(name: str, brand: str) -> str:
    name = name.strip()
    if brand:
        brand_parts = [
            p.lower()
            for part in brand.replace("-", " ").split()
            for p in (part,)
            if len(p) > 2
        ]
        if brand.lower() != "csdc" and not any(p in name.lower() for p in brand_parts):
            name = f"{brand} {name}"
    return name


def _load_cars(install_root: Path) -> list[CarEntry]:
    cars: list[CarEntry] = []
    for car_id in list_cars_with_physics(install_root):
        ui_file = install_root / "content" / "cars" / car_id / "ui" / "ui_car.json"
        name = ""
        brand = ""
        if ui_file.is_file():
            try:
                data = json.loads(
                    ui_file.read_text(encoding="utf-8-sig", errors="replace"),
                    strict=False,
                )
                name = (data.get("name") or "").strip()
                brand = (data.get("brand") or "").strip()
            except Exception:
                pass
        if not name:
            clean = car_id[3:] if car_id.startswith("ks_") else car_id
            name = clean.replace("_", " ").title()
        else:
            name = _clean_car_name(name, brand)
        cars.append(CarEntry(id=car_id, name=name, brand=brand))
    cars.sort(key=lambda c: c.name.lower())
    return cars


def _load_tracks(install_root: Path) -> list[TrackEntry]:
    tracks: list[TrackEntry] = []
    for track_id in list_tracks(install_root):
        td = install_root / "content" / "tracks" / track_id
        name = ""
        ui_track = td / "ui" / "ui_track.json"
        if ui_track.is_file():
            try:
                data = json.loads(
                    ui_track.read_text(encoding="utf-8-sig", errors="replace"),
                    strict=False,
                )
                name = (data.get("name") or "").strip()
            except Exception:
                pass
        if not name:
            best = ""
            for p in sorted((td / "ui").glob("**/*.json")):
                if p.name in ("ui_track.json", "dlc_ui_track.json") and p.parent != td / "ui":
                    try:
                        data = json.loads(
                            p.read_text(encoding="utf-8-sig", errors="replace"),
                            strict=False,
                        )
                        layout_name = (data.get("name") or "").strip()
                        if layout_name:
                            parent_name = p.parent.name.lower()
                            if parent_name in (
                                "gp",
                                "layout_gp",
                                "layout_int",
                                "full",
                                "extended_circuit",
                                "nordschleife",
                            ):
                                best = layout_name
                                break
                            if not best:
                                best = layout_name
                    except Exception:
                        pass
            if best:
                name = best
        if not name:
            clean = track_id[3:] if track_id.startswith("ks_") else track_id
            name = clean.replace("_", " ").replace("-", " ").title()
        name = re.sub(r"\bGp\b", "GP", name)
        tracks.append(TrackEntry(id=track_id, name=name))
    tracks.sort(key=lambda t: t.name.lower())
    return tracks


@dataclass(frozen=True)
class Catalog:
    cars: tuple[CarEntry, ...]
    tracks: tuple[TrackEntry, ...]
    cars_by_id: dict[str, CarEntry]
    tracks_by_id: dict[str, TrackEntry]

    @classmethod
    def load(cls, install_root: Path) -> Catalog:
        install_root = Path(install_root)
        cars = _load_cars(install_root)
        tracks = _load_tracks(install_root)
        cars_by_id = {c.id: c for c in cars}
        tracks_by_id = {t.id: t for t in tracks}
        return cls(
            cars=tuple(cars),
            tracks=tuple(tracks),
            cars_by_id=cars_by_id,
            tracks_by_id=tracks_by_id,
        )

    def resolve_car(self, query: str) -> str | None:
        """Resolve a car query (id, id without ks_, or display name) to canonical car_id."""
        raw = query.strip()
        if not raw:
            return None
        if raw in self.cars_by_id:
            return raw
        low = raw.lower()
        for car_id in self.cars_by_id:
            if car_id.lower() == low:
                return car_id
        for car_id in self.cars_by_id:
            without_ks = car_id[3:] if car_id.startswith("ks_") else car_id
            if without_ks.lower() == low:
                return car_id
        for car in self.cars:
            if car.name.lower() == low:
                return car.id
        for car in self.cars:
            if low in car.name.lower() or low in car.id.lower():
                return car.id
        return None

    def resolve_track(self, query: str) -> str | None:
        """Resolve a track query (id, id without ks_, or display name) to canonical track_id."""
        raw = query.strip()
        if not raw:
            return None
        if raw in self.tracks_by_id:
            return raw
        low = raw.lower()
        for track_id in self.tracks_by_id:
            if track_id.lower() == low:
                return track_id
        for track_id in self.tracks_by_id:
            without_ks = track_id[3:] if track_id.startswith("ks_") else track_id
            if without_ks.lower() == low:
                return track_id
        for track in self.tracks:
            if track.name.lower() == low:
                return track.id
        for track in self.tracks:
            if low in track.name.lower() or low in track.id.lower():
                return track.id
        return None
