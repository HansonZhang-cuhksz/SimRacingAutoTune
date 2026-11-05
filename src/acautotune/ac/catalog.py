from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .cars import list_cars_with_physics
from .tracks import list_layouts, list_tracks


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
    track_id: str = ""
    layout_id: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "name": self.name,
            "track": self.track_id or self.id,
            "layout": self.layout_id,
        }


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


def _clean_track_name(name: str) -> str:
    return re.sub(r"\bGp\b", "GP", name.strip())


def _load_tracks(install_root: Path) -> list[TrackEntry]:
    tracks: list[TrackEntry] = []
    for track_id in list_tracks(install_root):
        td = install_root / "content" / "tracks" / track_id
        layouts = list_layouts(install_root, track_id)

        has_root_content = (td / "ai" / "fast_lane.ai").is_file() or (td / "data" / "sections.ini").is_file()

        if layouts:
            for layout_id in layouts:
                u = td / "ui" / layout_id / "ui_track.json"
                if not u.is_file():
                    u = td / "ui" / layout_id / "dlc_ui_track.json"
                name = ""
                if u.is_file():
                    try:
                        data = json.loads(
                            u.read_text(encoding="utf-8-sig", errors="replace"),
                            strict=False,
                        )
                        name = (data.get("name") or "").strip()
                    except Exception:
                        pass
                if not name:
                    clean_track = track_id[3:] if track_id.startswith("ks_") else track_id
                    clean_layout = layout_id.replace("layout_", "").replace("_", " ").title()
                    name = f"{clean_track.replace('_', ' ').title()} - {clean_layout}"
                name = _clean_track_name(name)
                tracks.append(
                    TrackEntry(
                        id=f"{track_id}/{layout_id}",
                        name=name,
                        track_id=track_id,
                        layout_id=layout_id,
                    )
                )

            # If it also has distinct root content and root ui_track.json, add root entry too
            if has_root_content and (td / "ui" / "ui_track.json").is_file():
                try:
                    data = json.loads(
                        (td / "ui" / "ui_track.json").read_text(encoding="utf-8-sig", errors="replace"),
                        strict=False,
                    )
                    root_name = (data.get("name") or "").strip()
                    if root_name and not any(t.name == root_name for t in tracks):
                        tracks.append(
                            TrackEntry(
                                id=track_id,
                                name=_clean_track_name(root_name),
                                track_id=track_id,
                                layout_id="",
                            )
                        )
                except Exception:
                    pass
        else:
            u = td / "ui" / "ui_track.json"
            name = ""
            if u.is_file():
                try:
                    data = json.loads(
                        u.read_text(encoding="utf-8-sig", errors="replace"),
                        strict=False,
                    )
                    name = (data.get("name") or "").strip()
                except Exception:
                    pass
            if not name:
                for p in sorted((td / "ui").glob("**/*.json")):
                    if p.name in ("ui_track.json", "dlc_ui_track.json") and p.parent != td / "ui":
                        try:
                            data = json.loads(
                                p.read_text(encoding="utf-8-sig", errors="replace"),
                                strict=False,
                            )
                            n = (data.get("name") or "").strip()
                            if n:
                                name = n
                                break
                        except Exception:
                            pass
            if not name:
                clean = track_id[3:] if track_id.startswith("ks_") else track_id
                name = clean.replace("_", " ").replace("-", " ").title()
            name = _clean_track_name(name)
            tracks.append(TrackEntry(id=track_id, name=name, track_id=track_id, layout_id=""))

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
        tracks_by_id: dict[str, TrackEntry] = {}

        # First pass: map default/primary layout for each base track_id
        for track_id in list_tracks(install_root):
            for t in tracks:
                if t.track_id == track_id and (
                    t.layout_id in ("gp", "layout_gp", "layout_gp_a", "full", "nordschleife", "")
                    or track_id not in tracks_by_id
                ):
                    tracks_by_id[track_id] = t
                    if t.layout_id in ("gp", "layout_gp", "layout_gp_a", "full", "nordschleife"):
                        break

        # Second pass: map exact ids, layout variants, and hyphenated names
        for t in tracks:
            tracks_by_id[t.id] = t
            if t.layout_id:
                tracks_by_id[f"{t.track_id}-{t.layout_id}"] = t
            tracks_by_id.setdefault(t.track_id, t)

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
        norm_query = re.sub(r"[\s\-_/]+", " ", low).strip()
        for car in self.cars:
            norm_name = re.sub(r"[\s\-_/]+", " ", car.name.lower()).strip()
            norm_id = re.sub(r"[\s\-_/]+", " ", car.id.lower()).strip()
            if norm_query in (norm_name, norm_id):
                return car.id
        for car in self.cars:
            norm_name = re.sub(r"[\s\-_/]+", " ", car.name.lower()).strip()
            norm_id = re.sub(r"[\s\-_/]+", " ", car.id.lower()).strip()
            if norm_query in norm_name or norm_query in norm_id:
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
            return self.tracks_by_id[raw].id
        low = raw.lower()
        for key, entry in self.tracks_by_id.items():
            if key.lower() == low:
                return entry.id
        for key, entry in self.tracks_by_id.items():
            without_ks = key[3:] if key.startswith("ks_") else key
            if without_ks.lower() == low:
                return entry.id
        for track in self.tracks:
            if track.name.lower() == low:
                return track.id
        norm_query = re.sub(r"[\s\-_/]+", " ", low).strip()
        for track in self.tracks:
            norm_name = re.sub(r"[\s\-_/]+", " ", track.name.lower()).strip()
            norm_id = re.sub(r"[\s\-_/]+", " ", track.id.lower()).strip()
            if norm_query in (norm_name, norm_id):
                return track.id
        for track in self.tracks:
            norm_name = re.sub(r"[\s\-_/]+", " ", track.name.lower()).strip()
            norm_id = re.sub(r"[\s\-_/]+", " ", track.id.lower()).strip()
            if norm_query in norm_name or norm_query in norm_id:
                return track.id
        for track in self.tracks:
            if low in track.name.lower() or low in track.id.lower():
                return track.id
        return None
