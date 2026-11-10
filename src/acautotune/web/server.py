"""The local web server the GUI is.

One page, served to a browser on this machine. The server answers the page's
requests and starts the work that takes time on a worker, so the page stays
alive while a stint runs or a model thinks.

Nothing here decides anything the program does not already decide. The cars
and tracks are the game's own, the profiles are the driver's own files, the
optimizer is the command-line staged global search, and the chat is the
program's own conversation. This is the same program the command line is,
reached a different way.
"""

from __future__ import annotations

import contextlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

from ..ac.catalog import Catalog
from ..paths import discover
from ..paths import app_root
from . import worker
from .state import PageState, locked

if TYPE_CHECKING:
    from ..ac.cars import SetupParameter

#: The address the server binds. Loopback only, so nothing it serves is
#: reachable from anywhere but this machine.
HOST = "127.0.0.1"
PORT = 8471

_REPO_ROOT = app_root()
_PAGE = Path(__file__).resolve().parent / "page.html"
_CATALOG: Catalog | None = None
_CAR_BOUNDARIES: dict[str, dict[str, SetupParameter]] = {}


def _paths():
    return discover()


def get_car_boundaries(install_root: Path, car: str) -> dict[str, SetupParameter]:
    """Retrieve pre-read parameter boundaries for a car, loading and caching if needed."""
    from ..ac.cars import car_all_parameters

    if car not in _CAR_BOUNDARIES:
        try:
            _CAR_BOUNDARIES[car] = car_all_parameters(install_root, car)
        except Exception:
            _CAR_BOUNDARIES[car] = {}
    return _CAR_BOUNDARIES[car]


def preload_all_car_boundaries(install_root: Path, catalog: Catalog) -> int:
    """Read the possible range of parameters at startup for all cars in the catalog."""
    from ..ac.cars import car_all_parameters

    count = 0
    for car in catalog.cars:
        if car.id not in _CAR_BOUNDARIES:
            with contextlib.suppress(Exception):
                _CAR_BOUNDARIES[car.id] = car_all_parameters(install_root, car.id)
                count += 1
    return count


def load_catalog(install_root: Path | None = None) -> Catalog:
    global _CATALOG
    if _CATALOG is None:
        root = install_root or _paths().install_root
        _CATALOG = Catalog.load(root)
        preload_all_car_boundaries(root, _CATALOG)
    return _CATALOG


class _Handler(BaseHTTPRequestHandler):
    state: PageState
    catalog: Catalog | None = None

    def log_message(self, *args):  # keep the console clean
        pass

    def _get_catalog(self) -> Catalog:
        return self.catalog if self.catalog is not None else load_catalog()

    def _resolve_car(self, car: str) -> str:
        resolved = self._get_catalog().resolve_car(car)
        return resolved or car

    def _resolve_track(self, track: str) -> str:
        resolved = self._get_catalog().resolve_track(track)
        return resolved or track

    def _parse_track(self, track_raw: str) -> tuple[str, str]:
        """Split a track reference into (track_id, layout_id)."""
        resolved = self._resolve_track(track_raw) or track_raw
        entry = self._get_catalog().tracks_by_id.get(resolved)
        if entry is not None:
            return entry.track_id or entry.id, entry.layout_id
        if "/" in resolved:
            track_name, _, layout_name = resolved.partition("/")
            return track_name, layout_name
        if "-" in resolved:
            from ..ac.laptimes import split_track_layout

            track_name, layout_name = split_track_layout(
                resolved, [e.track_id for e in self._get_catalog().tracks]
            )
            return track_name, layout_name
        return resolved, ""

    # -- helpers ---------------------------------------------------------

    def _send_json(self, payload: object, code: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length))
        except (ValueError, json.JSONDecodeError):
            return {}

    # -- routes ----------------------------------------------------------

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            self._send_page()
        elif url.path == "/api/state":
            self._send_json(self.state.snapshot())
        elif url.path == "/api/cars":
            catalog = self._get_catalog()
            self._send_json({"cars": [c.as_dict() for c in catalog.cars]})
        elif url.path == "/api/tracks":
            catalog = self._get_catalog()
            self._send_json({"tracks": [t.as_dict() for t in catalog.tracks]})
        elif url.path == "/api/profiles":
            query = parse_qs(url.query)
            car = self._resolve_car(query.get("car", [""])[0])
            track_id, _ = self._parse_track(query.get("track", [""])[0])
            self._send_json({"profiles": _list_profiles(car, track_id)})
        elif url.path == "/api/parameters":
            query = parse_qs(url.query)
            car = self._resolve_car(query.get("car", [""])[0])
            self._send_json({"parameters": _list_parameters(car)})
        elif url.path == "/api/chat/history":
            query = parse_qs(url.query)
            car = self._resolve_car(query.get("car", [""])[0])
            track_id, layout_id = self._parse_track(query.get("track", [""])[0])
            self._send_json(self._get_chat_history(car, track_id, layout_id))
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        url = urlparse(self.path)
        body = self._read_body()
        if url.path == "/api/optimize":
            self._start_optimize(body)
        elif url.path == "/api/optimize/stop":
            self._stop_optimize()
        elif url.path == "/api/chat":
            self._start_chat(body)
        elif url.path == "/api/chat/reset":
            self._reset_chat(body)
        elif url.path == "/api/profile":
            self._save_profile(body)
        elif url.path == "/api/profile/apply":
            self._apply_profile(body)
        elif url.path == "/api/profile/delete":
            self._delete_profile(body)
        else:
            self._send_json({"error": "not found"}, 404)

    # -- the work --------------------------------------------------------

    def _send_page(self) -> None:
        html = _PAGE.read_text(encoding="utf-8")
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _start_optimize(self, body: dict) -> None:
        with locked():
            if self.state.run.running:
                self._send_json({"error": "a run is already in progress"}, 409)
                return
        car = self._resolve_car(str(body.get("car", "")))
        track_id, layout_id = self._parse_track(str(body.get("track", "")))
        profile = str(body.get("profile", "")).strip()
        folder = str(body.get("folder", "")).strip()
        if not car or not track_id:
            self._send_json({"error": "car and track are needed"}, 400)
            return

        # If a specific profile was requested, start optimization from its values
        if profile:
            paths = _paths()
            s_folder = folder or (track_id or "generic")
            source = paths.setups_root / car / s_folder / (
                profile if profile.endswith(".ini") else f"{profile}.ini"
            )
            if source.is_file():
                from ..ac.setups import read_setup, write_setup

                try:
                    setup_vals = read_setup(source)
                    track_last = paths.setups_root / car / track_id / "last.ini"
                    gen_last = paths.setups_root / car / "generic" / "last.ini"
                    write_setup(track_last, setup_vals)
                    write_setup(gen_last, setup_vals)
                except Exception as error:
                    self._send_json(
                        {"error": f"could not load starting profile: {error}"}, 400
                    )
                    return

        laps = int(body.get("laps", 8))
        try:
            worker.start_global_optimize(
                self.state,
                _paths(),
                car,
                track_id,
                laps,
                starting_profile=profile,
                starting_folder=folder,
                layout_id=layout_id,
            )
        except TypeError:
            try:
                worker.start_global_optimize(
                    self.state,
                    _paths(),
                    car,
                    track_id,
                    laps,
                    starting_profile=profile,
                    starting_folder=folder,
                )
            except TypeError:
                worker.start_global_optimize(self.state, _paths(), car, track_id, laps)
        self._send_json({"started": True})

    def _stop_optimize(self) -> None:
        worker.stop_optimize(self.state)
        self._send_json({"ok": True, "stage": "stopping"})

    def _start_chat(self, body: dict) -> None:
        with locked():
            if self.state.chat.thinking:
                self._send_json(
                    {
                        "error": "the mechanic is still working on your previous request; please wait"
                    },
                    409,
                )
                return
        message = str(body.get("message", "")).strip()
        if not message:
            self._send_json({"error": "a message is needed"}, 400)
            return
        car = self._resolve_car(str(body.get("car", "")))
        track_id, layout_id = self._parse_track(str(body.get("track", "")))
        if not car or not track_id:
            self._send_json(
                {"error": "a car and a track are needed to talk with the mechanic"},
                400,
            )
            return
        try:
            worker.start_agent_chat(self.state, _paths(), car, track_id, message, layout_id=layout_id)
        except TypeError:
            worker.start_agent_chat(self.state, _paths(), car, track_id, message)
        self._send_json({"started": True})

    def _reset_chat(self, body: dict) -> None:
        car = self._resolve_car(str(body.get("car", "")))
        track_id, layout_id = self._parse_track(str(body.get("track", "")))
        worker.reset_agent_chat(self.state, car, track_id, layout_id=layout_id)
        self._send_json({"reset": True})

    def _get_chat_history(
        self, car: str, track_id: str, layout_id: str = ""
    ) -> dict[str, Any]:
        if not car or not track_id:
            return {"messages": [], "thinking": self.state.chat.thinking}
        track_tag = f"{track_id}__{layout_id}" if layout_id else (track_id or "generic")
        transcript_path = (
            _REPO_ROOT / "var" / "agent" / f"web__{car}__{track_tag}.json"
        )
        messages: list[dict[str, str]] = []
        model = ""
        if transcript_path.is_file():
            try:
                data = json.loads(transcript_path.read_text(encoding="utf-8"))
                raw_messages = data.get("messages", [])
                model = data.get("model", "")
                tool_results: dict[str, str] = {}
                for m in raw_messages:
                    if m.get("role") == "tool":
                        cid = m.get("tool_call_id", "")
                        content = str(m.get("content", ""))
                        try:
                            res_obj = json.loads(content)
                            if isinstance(res_obj, dict) and "error" in res_obj:
                                tool_results[cid] = f"error: {res_obj['error']}"
                            else:
                                tool_results[cid] = "ok"
                        except Exception:
                            tool_results[cid] = "ok"

                for m in raw_messages:
                    role = m.get("role")
                    content = m.get("content")
                    if role == "user" and content:
                        messages.append({"who": "you", "text": str(content).strip()})
                    elif role == "assistant":
                        if content and str(content).strip():
                            item: dict[str, str] = {
                                "who": "mechanic",
                                "text": str(content).strip(),
                            }
                            if model:
                                item["model"] = model
                            messages.append(item)
                        for tc in (m.get("tool_calls") or []):
                            name = tc.get("function", {}).get("name", "tool")
                            outcome = tool_results.get(tc.get("id", ""), "ok")
                            messages.append(
                                {"who": "mechanic", "text": f"tool: {name} -> {outcome}"}
                            )
            except Exception:
                pass

        with locked():
            thinking = self.state.chat.thinking
            display_track = f"{track_id}/{layout_id}" if layout_id else track_id
            if (
                self.state.chat.car == car
                and self.state.chat.track == display_track
                and self.state.chat.said
            ):
                if not messages:
                    messages = list(self.state.chat.said)
                else:
                    known_texts = {m["text"] for m in messages}
                    for live_msg in self.state.chat.said:
                        if live_msg.get("text") not in known_texts:
                            messages.append(dict(live_msg))

        from ..agent.client import chain_from_environment

        chain = chain_from_environment()
        primary_model = model or (chain[0] if chain else "")
        return {
            "messages": messages,
            "thinking": thinking,
            "model": primary_model,
            "chain": list(chain),
        }

    def _save_profile(self, body: dict) -> None:
        car = self._resolve_car(str(body.get("car", "")))
        track_id, _ = self._parse_track(str(body.get("track", "")))
        name = str(body.get("name", "")).strip()
        values = body.get("values", {})
        source_profile = str(body.get("source_profile", "")).strip()
        source_folder = str(body.get("source_folder", "")).strip() or str(
            body.get("folder", "")
        ).strip()
        dest_folder = str(body.get("dest_folder", "")).strip() or source_folder
        use_default = bool(body.get("use_default", False))
        if not car or not name:
            self._send_json({"error": "car and name are needed"}, 400)
            return
        try:
            path = _write_profile(
                _paths(),
                car,
                track_id,
                name,
                values=values,
                source_profile=source_profile,
                source_folder=source_folder,
                dest_folder=dest_folder,
                use_default=use_default,
            )
        except Exception as error:
            self._send_json({"error": str(error)}, 400)
            return
        self._send_json({"saved": str(path)})

    def _apply_profile(self, body: dict) -> None:
        car = self._resolve_car(str(body.get("car", "")))
        track_id, _ = self._parse_track(str(body.get("track", "")))
        folder_name = str(body.get("folder", "")).strip() or (track_id or "generic")
        name = str(body.get("name", "")).strip()
        values = body.get("values", {})
        if not car or not name:
            self._send_json({"error": "car and name are needed"}, 400)
            return
        from ..ac.setups import read_setup, write_setup

        paths = _paths()
        source_folder = paths.setups_root / car / folder_name
        source_path = source_folder / (name if name.endswith(".ini") else f"{name}.ini")
        if not source_path.is_file():
            alt_folder = "generic" if folder_name != "generic" else (track_id or "generic")
            alt_path = (
                paths.setups_root
                / car
                / alt_folder
                / (name if name.endswith(".ini") else f"{name}.ini")
            )
            if alt_path.is_file():
                source_path = alt_path
            else:
                self._send_json({"error": "setup profile not found"}, 404)
                return
        try:
            setup = read_setup(source_path)
            if values:
                all_params = get_car_boundaries(paths.install_root, car)
                for key, val in values.items():
                    val_float = float(val)
                    key_upper = key.upper()
                    if key_upper in all_params:
                        param = all_params[key_upper]
                        if not param.is_legal(val_float):
                            self._send_json(
                                {
                                    "error": f"{key} = {val} is not legal for {car} "
                                    f"({'clicks 0..' + str(param.click_count - 1) if param.stores_click_index else f'{param.minimum}..{param.maximum} step {param.step}'})"
                                },
                                400,
                            )
                            return
                    elif val_float < 0 and not key_upper.startswith(("CAMBER", "TOE")):
                        self._send_json(
                            {"error": f"{key} = {val} cannot be negative for {car}"},
                            400,
                        )
                        return
                    setup = setup.with_value(key_upper, val_float)
        except Exception as error:
            self._send_json({"error": f"could not read setup: {error}"}, 400)
            return

        targets = []
        if track_id and track_id != "generic":
            track_folder = paths.setups_root / car / track_id
            track_folder.mkdir(parents=True, exist_ok=True)
            t_path = track_folder / "last.ini"
            write_setup(t_path, setup)
            targets.append(str(t_path))

        gen_folder = paths.setups_root / car / "generic"
        gen_folder.mkdir(parents=True, exist_ok=True)
        g_path = gen_folder / "last.ini"
        write_setup(g_path, setup)
        targets.append(str(g_path))

        self._send_json({"applied": True, "name": name, "targets": targets})

    def _delete_profile(self, body: dict) -> None:
        car = self._resolve_car(str(body.get("car", "")))
        track_id, _ = self._parse_track(str(body.get("track", "")))
        folder_name = str(body.get("folder", "")).strip() or (track_id or "generic")
        name = str(body.get("name", "")).strip()
        if not car or not name:
            self._send_json({"error": "car and name are needed"}, 400)
            return
        folder = _paths().setups_root / car / folder_name
        target = folder / (name if name.endswith(".ini") else f"{name}.ini")
        # Only a file this program would have written is removed: one inside
        # the car's own setups folder, never the file the game keeps.
        if target.parent != folder or not target.is_file():
            self._send_json({"error": "no such profile"}, 404)
            return
        if target.name == "last.ini":
            self._send_json({"error": "the file the game keeps is not removed"}, 400)
            return
        try:
            target.unlink()
        except OSError as error:
            self._send_json({"error": str(error)}, 400)
            return
        self._send_json({"deleted": name})


# -- the data the routes read ---------------------------------------------


def _list_cars() -> list[dict[str, str]]:
    return [c.as_dict() for c in load_catalog().cars]


def _list_tracks() -> list[dict[str, str]]:
    return [t.as_dict() for t in load_catalog().tracks]


def _list_profiles(car: str, track: str) -> list[dict]:
    from datetime import datetime

    from ..ac.setups import list_setups, read_setup

    if not car:
        return []
    setups_root = _paths().setups_root
    found = []
    seen: set[str] = set()

    folders_to_check: list[str] = []
    if track and track != "generic":
        folders_to_check.append(track)
    folders_to_check.append("generic")

    for folder_name in folders_to_check:
        folder = setups_root / car / folder_name
        if not folder.is_dir():
            continue
        for path in list_setups(setups_root, car, folder_name):
            try:
                setup = read_setup(path)
            except Exception:
                continue
            key = f"{folder_name}/{path.name}"
            if key in seen:
                continue
            seen.add(key)

            if path.name == "autotune-result.ini":
                tag = "optimal"
            elif path.name == "last.ini":
                tag = "active"
            elif folder_name == "generic":
                tag = "generic"
            else:
                tag = "track"

            try:
                mod_str = datetime.fromtimestamp(path.stat().st_mtime).strftime(
                    "%Y-%m-%d %H:%M"
                )
            except Exception:
                mod_str = ""

            found.append(
                {
                    "name": path.name,
                    "folder": folder_name,
                    "tag": tag,
                    "modified": mod_str,
                    "values": {k: v for k, v in sorted(setup.values.items())},
                }
            )

    tag_priority = {"optimal": 0, "track": 1, "active": 2, "generic": 3}
    found.sort(key=lambda p: (tag_priority.get(p["tag"], 9), p["name"]))
    return found


def _list_parameters(car: str) -> list[dict]:
    """The adjustable parameters the car declares, with ranges and step sizes."""
    params = get_car_boundaries(_paths().install_root, car)
    compounds: list[str] = []
    try:
        from ..ac.cars import read_car
        spec = read_car(_paths().install_root, car)
        compounds = [c.name for c in spec.compounds]
    except Exception:
        pass

    result = []
    for p in params.values():
        entry = {
            "key": p.key,
            "name": p.name or p.key,
            "tab": p.tab or "GENERAL",
            "min": p.minimum,
            "max": p.maximum,
            "step": p.step if p.step > 0 else 1.0,
            "show_clicks": p.show_clicks,
            "stores_click_index": p.stores_click_index,
            "click_count": p.click_count,
            "min_stored": 0.0 if p.stores_click_index else p.minimum,
            "max_stored": float(p.click_count - 1) if p.stores_click_index else p.maximum,
            "step_stored": 1.0 if p.stores_click_index else (p.step if p.step > 0 else 1.0),
        }
        if p.key == "TYRES" and compounds:
            entry["compound_names"] = compounds
        result.append(entry)
    return result


def _write_profile(
    paths,
    car: str,
    track: str,
    name: str,
    values: dict | None = None,
    source_profile: str = "",
    source_folder: str = "",
    dest_folder: str = "",
    use_default: bool = False,
) -> Path:
    from ..ac.cars import read_car
    from ..ac.setups import SetupError, default_setup, last_setup_path, read_setup, write_setup

    values = values or {}
    base = None

    if not use_default and source_profile:
        s_folder = source_folder or (track or "generic")
        cand = (
            paths.setups_root
            / car
            / s_folder
            / (
                source_profile
                if source_profile.endswith(".ini")
                else f"{source_profile}.ini"
            )
        )
        if cand.is_file():
            with contextlib.suppress(Exception):
                base = read_setup(cand)

    if base is None and not use_default:
        candidates = [
            paths.setups_root / car / (track or "generic") / "autotune-result.ini",
            paths.setups_root / car / (track or "generic") / "last.ini",
            paths.setups_root / car / "generic" / "autotune-result.ini",
            paths.setups_root / car / "generic" / "last.ini",
        ]
        for cand in candidates:
            if cand.is_file():
                try:
                    base = read_setup(cand)
                    break
                except Exception:
                    continue

    if base is None and not use_default:
        last = last_setup_path(paths.setups_root, car)
        if last is not None:
            with contextlib.suppress(Exception):
                base = read_setup(last)

    spec = None
    with contextlib.suppress(Exception):
        spec = read_car(paths.install_root, car)

    if base is None or use_default:
        if spec is not None:
            base = default_setup(spec)
        else:
            raise SetupError(f"could not determine a base setup for {car}")

    all_params = get_car_boundaries(paths.install_root, car)

    updated = base
    for key, value in values.items():
        val_float = float(value)
        key_upper = key.upper()
        if key_upper in all_params:
            param = all_params[key_upper]
            if not param.is_legal(val_float):
                from ..ac.cars import derive_stored_scale

                scale = derive_stored_scale(param, [val_float])
                if scale is None:
                    raise SetupError(
                        f"{key} = {value} is not legal for {car} "
                        f"({'clicks 0..' + str(param.click_count - 1) if param.stores_click_index else f'{param.minimum}..{param.maximum} step {param.step}'})"
                    )
        elif val_float < 0 and not key_upper.startswith(("CAMBER", "TOE")):
            raise SetupError(f"{key} = {value} cannot be negative for {car}")
        updated = updated.with_value(key_upper, val_float)

    target_folder = dest_folder or source_folder or (track or "generic")
    folder = paths.setups_root / car / target_folder
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (name if name.endswith(".ini") else f"{name}.ini")
    write_setup(target, updated)
    return target


def main() -> int:
    paths = _paths()
    catalog = load_catalog(paths.install_root)
    state = PageState()
    handler = type("Handler", (_Handler,), {"state": state, "catalog": catalog})
    server = ThreadingHTTPServer((HOST, PORT), handler)
    print(
        f"loaded {len(catalog.cars)} cars and {len(catalog.tracks)} tracks from {paths.install_root}"
    )
    print(f"pre-read parameter boundaries for {len(_CAR_BOUNDARIES)} cars at startup")
    print(f"the GUI is at http://{HOST}:{PORT} -- open it in a browser")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
