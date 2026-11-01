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

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from ..paths import discover
from . import worker
from .state import PageState, locked

#: The address the server binds. Loopback only, so nothing it serves is
#: reachable from anywhere but this machine.
HOST = "127.0.0.1"
PORT = 8471

_PAGE = Path(__file__).resolve().parent / "page.html"


def _paths():
    return discover()


class _Handler(BaseHTTPRequestHandler):
    state: PageState
    candidates: list

    def log_message(self, *args):  # keep the console clean
        pass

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
            self._send_json({"cars": _list_cars()})
        elif url.path == "/api/tracks":
            self._send_json({"tracks": _list_tracks()})
        elif url.path == "/api/profiles":
            query = parse_qs(url.query)
            car = query.get("car", [""])[0]
            track = query.get("track", [""])[0]
            self._send_json({"profiles": _list_profiles(car, track)})
        elif url.path == "/api/parameters":
            query = parse_qs(url.query)
            car = query.get("car", [""])[0]
            self._send_json({"parameters": _list_parameters(car)})
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        url = urlparse(self.path)
        body = self._read_body()
        if url.path == "/api/optimize":
            self._start_optimize(body)
        elif url.path == "/api/chat":
            self._start_chat(body)
        elif url.path == "/api/profile":
            self._save_profile(body)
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
        car = str(body.get("car", ""))
        track = str(body.get("track", ""))
        laps = int(body.get("laps", 8) or 8)
        if not car or not track:
            self._send_json({"error": "car and track are needed"}, 400)
            return
        worker.start_global_optimize(self.state, _paths(), car, track, laps)
        self._send_json({"started": True})

    def _start_chat(self, body: dict) -> None:
        message = str(body.get("message", "")).strip()
        if not message:
            self._send_json({"error": "a message is needed"}, 400)
            return
        car = str(body.get("car", ""))
        track = str(body.get("track", ""))
        if body.get("agent"):
            if not car or not track:
                self._send_json(
                    {"error": "a car and a track are needed to talk with the agent"},
                    400,
                )
                return
            worker.start_agent_chat(self.state, _paths(), car, track, message)
            self._send_json({"started": True})
            return
        if not self.candidates:
            self._send_json(
                {
                    "error": "no model can answer: the machine's provider "
                    "configuration has no provider with a real key"
                },
                503,
            )
            return
        car = str(body.get("car", ""))
        track = str(body.get("track", ""))
        worker.start_chat(
            self.state, self.candidates, message,
            lambda: _build_facts(car, track),
        )
        self._send_json({"started": True})

    def _material_for(self):
        return _build_facts()

    def _save_profile(self, body: dict) -> None:
        car = str(body.get("car", ""))
        track = str(body.get("track", ""))
        name = str(body.get("name", "")).strip()
        values = body.get("values", {})
        if not car or not name:
            self._send_json({"error": "car and name are needed"}, 400)
            return
        try:
            path = _write_profile(_paths(), car, track, name, values)
        except Exception as error:
            self._send_json({"error": str(error)}, 400)
            return
        self._send_json({"saved": str(path)})

    def _delete_profile(self, body: dict) -> None:
        car = str(body.get("car", ""))
        track = str(body.get("track", ""))
        name = str(body.get("name", "")).strip()
        if not car or not name:
            self._send_json({"error": "car and name are needed"}, 400)
            return
        folder = _paths().setups_root / car / (track or "generic")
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


def _list_cars() -> list[str]:
    from ..ac.cars import list_cars_with_physics

    return list_cars_with_physics(_paths().install_root)


def _list_tracks() -> list[str]:
    from ..ac.tracks import list_tracks

    return list_tracks(_paths().install_root)


def _list_profiles(car: str, track: str) -> list[dict]:
    from ..ac.setups import list_setups, read_setup

    root = _paths().setups_root / car / (track or "generic")
    if not root.is_dir():
        return []
    found = []
    for path in list_setups(_paths().setups_root, car, track or "generic"):
        try:
            setup = read_setup(path)
        except Exception:
            continue
        found.append(
            {
                "name": path.name,
                "values": {k: v for k, v in sorted(setup.values.items())},
            }
        )
    return found


def _list_parameters(car: str) -> list[dict]:
    """The adjustable parameters the car declares, for the dropdown."""
    from ..ac.cars import read_car

    spec = read_car(_paths().install_root, car)
    return [{"key": key} for key in spec.parameter_keys]


def _write_profile(paths, car: str, track: str, name: str, values: dict) -> Path:
    from ..ac.setups import last_setup_path, read_setup, write_setup

    base = read_setup(last_setup_path(paths.setups_root, car))
    updated = base
    for key, value in values.items():
        updated = updated.with_value(key.upper(), float(value))
    folder = paths.setups_root / car / (track or "generic")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (name if name.endswith(".ini") else f"{name}.ini")
    write_setup(target, updated)
    return target


def _build_facts(car_id: str, track_id: str):
    """The facts the model is given, from the newest session of this car here.

    Without a session the facts are empty and the model is told so, rather
    than inventing numbers: an answer built on nothing it was given is a guess
    dressed as a measurement.
    """
    from ..assistant.facts import Material, for_the_driver
    from ..telemetry.features import analyse
    from ..telemetry.ingest import read_log

    log = _newest_log()
    if log is None:
        return for_the_driver(Material(car_id=car_id, measurements=(), evidence=(), laps=0))
    try:
        data = read_log(log)
    except Exception:
        return for_the_driver(Material(car_id=car_id, measurements=(), evidence=(), laps=0))
    session = analyse(data)
    measurements = []
    if session.best_lap_s is not None:
        measurements.append(("best_lap_s", session.best_lap_s))
    if session.median_lap_s is not None:
        measurements.append(("median_lap_s", session.median_lap_s))
    evidence = [f"best lap {session.best_lap_s:.3f} s"] if session.best_lap_s else []
    return for_the_driver(
        Material(
            car_id=car_id,
            measurements=tuple(measurements),
            evidence=tuple(evidence),
            laps=len(session.valid_laps),
        )
    )


def _newest_log() -> Path | None:
    from acautotune.cli import _telemetry_folder

    logs = sorted(_telemetry_folder().glob("*.csv"), key=lambda p: p.stat().st_mtime)
    return logs[-1] if logs else None


def build_candidates() -> list:
    from ..assistant.client import LlmSettings

    return LlmSettings.candidates()


def main() -> int:
    candidates = build_candidates()
    state = PageState()
    handler = type("Handler", (_Handler,), {"state": state, "candidates": candidates})
    server = ThreadingHTTPServer((HOST, PORT), handler)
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
