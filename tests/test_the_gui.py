"""The GUI: one page, a server, and a worker.

The server answers the page and starts the work that takes time on the worker,
so the page stays alive while a stint runs or a model thinks. These tests run
the server against the real machine's data, with the game stood in for on the
routes that would drive it.
"""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

from acautotune.web import server
from acautotune.web.state import PageState

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A live server on an ephemeral port, so the routes run for real."""
    state = PageState()
    handler = type("Handler", (server._Handler,), {"state": state})
    httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def _get(client, path):
    conn = HTTPConnection("127.0.0.1", client.server_port)
    conn.request("GET", path)
    response = conn.getresponse()
    body = json.loads(response.read())
    conn.close()
    return response.status, body


def _post(client, path, payload):
    conn = HTTPConnection("127.0.0.1", client.server_port)
    conn.request(
        "POST",
        path,
        body=json.dumps(payload),
        headers={"Content-Type": "application/json"},
    )
    response = conn.getresponse()
    body = json.loads(response.read())
    conn.close()
    return response.status, body


def test_the_page_is_served(client) -> None:
    conn = HTTPConnection("127.0.0.1", client.server_port)
    conn.request("GET", "/")
    response = conn.getresponse()
    text = response.read().decode("utf-8")
    conn.close()
    assert response.status == 200
    assert "ACAutoTune" in text
    assert "Find optimal setup" in text
    assert "opt-stop-btn" in text
    assert "Stop searching" in text


def test_stop_optimize_endpoint(client) -> None:
    code, body = _post(client, "/api/optimize/stop", {})
    assert code == 200
    assert body.get("ok") is True

    _, s = _get(client, "/api/state")
    assert s["run"]["stop_requested"] is True


def test_the_cars_and_tracks_come_from_the_game(client) -> None:
    _, cars = _get(client, "/api/cars")
    _, tracks = _get(client, "/api/tracks")
    car_ids = [c["id"] if isinstance(c, dict) else c for c in cars["cars"]]
    track_ids = [t["id"] if isinstance(t, dict) else t for t in tracks["tracks"]]
    assert "bmw_z4_gt3" in car_ids
    assert "magione" in track_ids
    bmw = next(c for c in cars["cars"] if (c["id"] if isinstance(c, dict) else c) == "bmw_z4_gt3")
    if isinstance(bmw, dict):
        assert bmw["name"] == "BMW Z4 GT3"


def test_the_parameters_come_from_the_car(client) -> None:
    _, body = _get(client, "/api/parameters?car=bmw_z4_gt3")
    keys = [p["key"] for p in body["parameters"]]
    assert "PRESSURE_LF" in keys
    assert "ARB_FRONT" in keys
    param_map = {p["key"]: p for p in body["parameters"]}
    p_lf = param_map["PRESSURE_LF"]
    assert p_lf["tab"] == "TYRES"
    assert p_lf["min"] <= 20.0
    assert p_lf["max"] >= 30.0
    assert p_lf["stores_click_index"] is False

    p_arb = param_map["ARB_FRONT"]
    assert p_arb["tab"] == "SUSPENSIONS"
    assert p_arb["stores_click_index"] is True
    assert p_arb["click_count"] > 1
    assert p_arb["min_stored"] == 0.0
    assert p_arb["max_stored"] == float(p_arb["click_count"] - 1)


def test_a_profile_is_saved_with_custom_values(client, tmp_path, monkeypatch) -> None:
    from acautotune.ac.setups import read_setup
    from acautotune.paths import AcPaths, discover

    real = discover()
    documents = tmp_path / "documents"
    import shutil

    shutil.copytree(
        real.setups_root / "bmw_z4_gt3", documents / "setups" / "bmw_z4_gt3"
    )
    monkeypatch.setattr(
        server,
        "discover",
        lambda **kw: AcPaths(
            install_root=real.install_root,
            documents_root=documents,
            content_manager=real.content_manager,
        ),
    )
    code, saved = _post(
        client,
        "/api/profile",
        {
            "car": "bmw_z4_gt3",
            "track": "magione",
            "name": "custom-tune",
            "values": {"PRESSURE_LF": 24, "ARB_FRONT": 3},
        },
    )
    assert code == 200
    target = Path(saved["saved"])
    assert target.is_file()
    setup = read_setup(target)
    assert setup.get("PRESSURE_LF") == 24.0
    assert setup.get("ARB_FRONT") == 3.0


def test_a_profile_is_applied_with_custom_values(client, tmp_path, monkeypatch) -> None:
    from acautotune.ac.setups import read_setup
    from acautotune.paths import AcPaths, discover

    real = discover()
    documents = tmp_path / "documents"
    import shutil

    shutil.copytree(
        real.setups_root / "bmw_z4_gt3", documents / "setups" / "bmw_z4_gt3"
    )
    monkeypatch.setattr(
        server,
        "discover",
        lambda **kw: AcPaths(
            install_root=real.install_root,
            documents_root=documents,
            content_manager=real.content_manager,
        ),
    )
    code, res = _post(
        client,
        "/api/profile/apply",
        {
            "car": "bmw_z4_gt3",
            "track": "magione",
            "name": "last.ini",
            "folder": "generic",
            "values": {"PRESSURE_LF": 26, "ARB_FRONT": 2},
        },
    )
    assert code == 200
    assert res.get("applied") is True
    # Verify last.ini was written with modified values
    last_file = documents / "setups" / "bmw_z4_gt3" / "magione" / "last.ini"
    assert last_file.is_file()
    setup = read_setup(last_file)
    assert setup.get("PRESSURE_LF") == 26.0
    assert setup.get("ARB_FRONT") == 2.0


def test_saving_illegal_parameter_value_is_refused(client, tmp_path, monkeypatch) -> None:
    from acautotune.paths import AcPaths, discover

    real = discover()
    documents = tmp_path / "documents"
    import shutil

    shutil.copytree(
        real.setups_root / "bmw_z4_gt3", documents / "setups" / "bmw_z4_gt3"
    )
    monkeypatch.setattr(
        server,
        "discover",
        lambda **kw: AcPaths(
            install_root=real.install_root,
            documents_root=documents,
            content_manager=real.content_manager,
        ),
    )
    # PRESSURE_LF max is 48 on bmw_z4_gt3; 99 is illegal
    code, res = _post(
        client,
        "/api/profile",
        {
            "car": "bmw_z4_gt3",
            "track": "magione",
            "name": "illegal-test",
            "values": {"PRESSURE_LF": 99.0},
        },
    )
    assert code == 400
    assert "not legal" in res["error"] or "outside legal range" in res["error"]


def test_abs_and_electronics_parameters_are_listed_with_legal_bounds(client) -> None:
    # Test Cadillac ABS (boolean 0..1)
    _, cad_body = _get(client, "/api/parameters?car=cadillac_ct5v_blackwing_c")
    cad_params = {p["key"]: p for p in cad_body["parameters"]}
    assert "ABS" in cad_params
    assert cad_params["ABS"]["tab"] == "ELECTRONICS"
    assert cad_params["ABS"]["min"] == 0.0
    assert cad_params["ABS"]["max"] == 1.0
    assert cad_params["ABS"]["stores_click_index"] is True

    # Test BMW ABS (levels 0..11)
    _, bmw_body = _get(client, "/api/parameters?car=bmw_z4_gt3")
    bmw_params = {p["key"]: p for p in bmw_body["parameters"]}
    assert "ABS" in bmw_params
    assert bmw_params["ABS"]["tab"] == "ELECTRONICS"
    assert bmw_params["ABS"]["min"] == 0.0
    assert bmw_params["ABS"]["max"] == 11.0
    assert bmw_params["ABS"]["stores_click_index"] is True
    assert "TRACTION_CONTROL" in bmw_params
    assert "TYRES" in bmw_params


def test_car_parameter_boundaries_preloaded_at_startup() -> None:
    from acautotune.paths import discover

    paths = discover()
    server.load_catalog(paths.install_root)
    assert len(server._CAR_BOUNDARIES) > 0
    assert "bmw_z4_gt3" in server._CAR_BOUNDARIES
    assert "cadillac_ct5v_blackwing_c" in server._CAR_BOUNDARIES

    bmw_bounds = server._CAR_BOUNDARIES["bmw_z4_gt3"]
    assert "ABS" in bmw_bounds
    assert bmw_bounds["ABS"].minimum == 0.0
    assert bmw_bounds["ABS"].maximum == 11.0
    assert bmw_bounds["PRESSURE_LF"].minimum <= 20.0
    assert bmw_bounds["PRESSURE_LF"].maximum >= 40.0

    cad_bounds = server._CAR_BOUNDARIES["cadillac_ct5v_blackwing_c"]
    assert "ABS" in cad_bounds
    assert cad_bounds["ABS"].minimum == 0.0
    assert cad_bounds["ABS"].maximum == 1.0
    assert cad_bounds["FUEL"].minimum == 0.0
    assert cad_bounds["FUEL"].maximum == 66.0


def test_negative_abs_is_refused_on_save_and_apply(client, tmp_path, monkeypatch) -> None:
    from acautotune.paths import AcPaths, discover

    real = discover()
    documents = tmp_path / "documents"
    import shutil

    shutil.copytree(
        real.setups_root / "cadillac_ct5v_blackwing_c",
        documents / "setups" / "cadillac_ct5v_blackwing_c",
    )
    monkeypatch.setattr(
        server,
        "discover",
        lambda **kw: AcPaths(
            install_root=real.install_root,
            documents_root=documents,
            content_manager=real.content_manager,
        ),
    )
    # 1. Negative ABS in /api/profile
    code, res = _post(
        client,
        "/api/profile",
        {
            "car": "cadillac_ct5v_blackwing_c",
            "track": "magione",
            "name": "negative-abs-test",
            "values": {"ABS": -1},
        },
    )
    assert code == 400
    assert "not legal" in res["error"] or "cannot be negative" in res["error"]

    # 2. Negative ABS in /api/profile/apply
    code, res = _post(
        client,
        "/api/profile/apply",
        {
            "car": "cadillac_ct5v_blackwing_c",
            "track": "magione",
            "name": "last.ini",
            "folder": "generic",
            "values": {"ABS": -2},
        },
    )
    assert code == 400
    assert "not legal" in res["error"] or "cannot be negative" in res["error"]

    # 3. ABS above maximum on Cadillac (max is 1, 2 is illegal)
    code, res = _post(
        client,
        "/api/profile",
        {
            "car": "cadillac_ct5v_blackwing_c",
            "track": "magione",
            "name": "too-high-abs",
            "values": {"ABS": 2},
        },
    )
    assert code == 400
    assert "not legal" in res["error"] or "outside legal range" in res["error"]

    # 4. Legal ABS = 1 succeeds
    code, res = _post(
        client,
        "/api/profile",
        {
            "car": "cadillac_ct5v_blackwing_c",
            "track": "magione",
            "name": "legal-abs",
            "values": {"ABS": 1},
        },
    )
    assert code == 200


def test_the_profiles_are_the_drivers_own_files(client) -> None:
    _, body = _get(client, "/api/profiles?car=bmw_z4_gt3&track=generic")
    names = [p["name"] for p in body["profiles"]]
    assert "last.ini" in names
    sample = body["profiles"][0]
    assert "PRESSURE_LF" in sample["values"] or "values" in sample


def test_a_profile_is_saved_and_deleted(client, tmp_path, monkeypatch) -> None:
    """A new profile is a new file, and delete removes only that file."""
    from acautotune.paths import AcPaths, discover

    real = discover()
    documents = tmp_path / "documents"
    import shutil

    shutil.copytree(
        real.setups_root / "bmw_z4_gt3", documents / "setups" / "bmw_z4_gt3"
    )
    monkeypatch.setattr(
        server,
        "discover",
        lambda **kw: AcPaths(
            install_root=real.install_root,
            documents_root=documents,
            content_manager=real.content_manager,
        ),
    )
    code, saved = _post(
        client,
        "/api/profile",
        {"car": "bmw_z4_gt3", "track": "magione", "name": "gui-test"},
    )
    assert code == 200
    target = Path(saved["saved"])
    assert target.is_file()
    assert target.name == "gui-test.ini"

    code, _ = _post(
        client,
        "/api/profile/delete",
        {"car": "bmw_z4_gt3", "track": "magione", "name": "gui-test"},
    )
    assert code == 200
    assert not target.is_file()


def test_the_file_the_game_keeps_is_never_deleted(client) -> None:
    code, body = _post(
        client,
        "/api/profile/delete",
        {"car": "bmw_z4_gt3", "track": "generic", "name": "last.ini"},
    )
    assert code == 400
    assert "not removed" in body["error"]


def test_the_optimize_refuses_a_second_run_while_one_is_live(client, monkeypatch) -> None:
    """The page cannot start a second stint on top of the first."""
    from acautotune.web import state as state_module

    state = PageState()
    with state_module.locked():
        state.run.running = True
    handler = type("Handler", (server._Handler,), {"state": state})
    httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    code, body = _post(
        httpd,
        "/api/optimize",
        {"car": "bmw_z4_gt3", "track": "magione", "parameter": "PRESSURE_LF"},
    )
    httpd.shutdown()
    httpd.server_close()
    assert code == 409
    assert "already in progress" in body["error"]


def test_the_optimize_starts_the_global_search_without_a_parameter(client, monkeypatch) -> None:
    calls = []

    def start(state, paths, car, track, laps):
        calls.append((state, paths, car, track, laps))

    monkeypatch.setattr(server.worker, "start_global_optimize", start)
    code, body = _post(
        client,
        "/api/optimize",
        {"car": "bmw_z4_gt3", "track": "magione", "laps": 8},
    )

    assert code == 200
    assert body == {"started": True}
    assert len(calls) == 1
    assert calls[0][2:] == ("bmw_z4_gt3", "magione", 8)


def test_the_sweep_values_bracket_the_value_the_car_runs() -> None:
    """The one-click optimizer drives the value the car is on and one step
    either side, which brackets a minimum when one is there."""
    from acautotune.ac.cars import read_car
    from acautotune.ac.setups import last_setup_path, read_setup
    from acautotune.paths import discover
    from acautotune.web.worker import _sweep_values

    paths = discover()
    spec = read_car(paths.install_root, "bmw_z4_gt3")
    base = read_setup(last_setup_path(paths.setups_root, "bmw_z4_gt3"))
    values = _sweep_values(spec, base, "PRESSURE_LF")
    anchor = spec.parameter("PRESSURE_LF").to_physical(base.get("PRESSURE_LF"))
    # The car may be sitting at a legal edge — a live run leaves it wherever
    # it measured — so the sweep has one neighbour there and two in the
    # middle. What has to hold is that the value the car is on is driven
    # first and that it is bracketed where a bracket exists.
    assert values[0] == pytest.approx(anchor)
    assert 2 <= len(values) <= 3


def test_the_chat_refuses_without_car_and_track(client) -> None:
    code, body = _post(client, "/api/chat", {"message": "hello"})
    assert code == 400
    assert "car and a track" in body["error"]


def test_the_chat_refuses_when_mechanic_already_thinking(client) -> None:
    client.RequestHandlerClass.state.chat.thinking = True
    try:
        code, body = _post(
            client,
            "/api/chat",
            {"message": "hello", "car": "bmw_z4_gt3", "track": "magione"},
        )
        assert code == 409
        assert "working on your previous request" in body["error"]
    finally:
        client.RequestHandlerClass.state.chat.thinking = False


def test_the_chat_history_is_served(client, tmp_path, monkeypatch) -> None:
    from acautotune.web import server

    var_dir = tmp_path / "var" / "agent"
    var_dir.mkdir(parents=True, exist_ok=True)
    transcript_file = var_dir / "web__bmw_z4_gt3__magione.json"
    transcript_data = {
        "model": "dummy-model",
        "messages": [
            {"role": "system", "content": "system prompt"},
            {"role": "user", "content": "car feels nervous"},
            {
                "role": "assistant",
                "content": "Let me check parameters.",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "list_parameters"}}
                ],
            },
            {"role": "tool", "tool_call_id": "c1", "content": "{\"status\": \"ok\"}"},
            {"role": "assistant", "content": "Parameters are okay."},
        ],
    }
    transcript_file.write_text(json.dumps(transcript_data), encoding="utf-8")
    monkeypatch.setattr(server, "_REPO_ROOT", tmp_path)

    code, body = _get(client, "/api/chat/history?car=bmw_z4_gt3&track=magione")
    assert code == 200
    msgs = body["messages"]
    assert len(msgs) == 4
    assert msgs[0] == {"who": "you", "text": "car feels nervous"}
    assert msgs[1] == {
        "who": "mechanic",
        "text": "Let me check parameters.",
        "model": "dummy-model",
    }
    assert msgs[2] == {"who": "mechanic", "text": "tool: list_parameters -> ok"}
    assert msgs[3] == {
        "who": "mechanic",
        "text": "Parameters are okay.",
        "model": "dummy-model",
    }


def test_state_includes_chat_context(client) -> None:
    client.RequestHandlerClass.state.chat.car = "bmw_z4_gt3"
    client.RequestHandlerClass.state.chat.track = "magione"
    try:
        code, body = _get(client, "/api/state")
        assert code == 200
        assert body["chat"]["car"] == "bmw_z4_gt3"
        assert body["chat"]["track"] == "magione"
    finally:
        client.RequestHandlerClass.state.chat.car = ""
        client.RequestHandlerClass.state.chat.track = ""


def test_build_the_envelope_skips_when_evidence_missing(tmp_path) -> None:
    from acautotune.paths import AcPaths
    from acautotune.web.worker import _build_the_envelope

    paths = AcPaths(
        install_root=tmp_path / "ac",
        documents_root=tmp_path / "docs",
        content_manager=None,
    )
    result = _build_the_envelope(paths, "nonexistent_car_1234", "nonexistent_track_1234")
    assert result is None


def test_envelope_before_the_run_skips_when_evidence_missing() -> None:
    from argparse import Namespace

    from acautotune.cli import _envelope_before_the_run

    args = Namespace(
        envelope=True,
        car="nonexistent_car_1234",
        track="nonexistent_track_1234",
    )
    result = _envelope_before_the_run(args)
    assert result is None


def test_optimize_endpoint_starts_global_search(client, monkeypatch) -> None:
    started_args = []

    def mock_start_global(state, paths, car, track, laps):
        started_args.append((car, track, laps))

    monkeypatch.setattr("acautotune.web.worker.start_global_optimize", mock_start_global)
    status, body = _post(
        client, "/api/optimize", {"car": "bmw_z4_gt3", "track": "magione", "laps": 8}
    )
    assert status == 200
    assert body.get("started") is True
    assert started_args == [("bmw_z4_gt3", "magione", 8)]


def test_global_optimize_error_filtering_ignores_display_cleanup(monkeypatch, tmp_path) -> None:
    from acautotune.paths import AcPaths
    from acautotune.web import worker
    from acautotune.web.state import PageState

    paths = AcPaths(
        install_root=tmp_path / "ac",
        documents_root=tmp_path / "docs",
        content_manager=None,
    )
    state = PageState()

    def fake_cmd_optimize(args):
        from acautotune import cli

        cli.console.print("optimization stopped: a setup needs at least 4 steady laps")
        cli.console.print("the owner's display settings are back")
        return 1

    monkeypatch.setattr("acautotune.cli.cmd_optimize", fake_cmd_optimize)
    monkeypatch.setattr("acautotune.web.worker._build_the_envelope", lambda *a, **k: None)

    worker._run_global_optimize(state, paths, "abarth500", "magione", 8)

    assert state.run.running is False
    assert state.run.error is not None
    assert "optimization stopped: a setup needs at least 4 steady laps" in state.run.error
    assert "display settings are back" not in state.run.error


def test_global_optimize_reads_evidence_from_repo_root(monkeypatch, tmp_path) -> None:
    import json

    from acautotune.paths import AcPaths
    from acautotune.web import worker
    from acautotune.web.state import PageState

    paths = AcPaths(
        install_root=tmp_path / "ac",
        documents_root=tmp_path / "docs",
        content_manager=None,
    )
    state = PageState()
    car_id = "test_car_root"
    track_id = "test_track_root"

    evidence_dir = worker._REPO_ROOT / "var" / "optimization"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence_file = evidence_dir / f"{car_id}__{track_id}.json"
    evidence_data = {
        "car_id": car_id,
        "track_id": track_id,
        "incumbent": {"mean_lap_s": 73.456, "point": [23.0]},
        "certificate": {"status": "best_measured", "reason": "simulated test"},
    }
    evidence_file.write_text(json.dumps(evidence_data), encoding="utf-8")

    try:
        def fake_cmd_optimize(args):
            return 0

        monkeypatch.setattr("acautotune.cli.cmd_optimize", fake_cmd_optimize)
        monkeypatch.setattr("acautotune.web.worker._build_the_envelope", lambda *a, **k: None)

        worker._run_global_optimize(state, paths, car_id, track_id, 8)

        assert state.run.running is False
        assert state.run.error == ""
        assert state.run.stage == "done: best_measured"
        assert state.run.best_s == 73.456
        assert state.run.log == str(evidence_file)
    finally:
        evidence_file.unlink(missing_ok=True)


def test_list_profiles_combines_track_and_generic_with_tags(tmp_path, monkeypatch, client) -> None:
    from acautotune.ac.setups import SetupValues, write_setup
    from acautotune.paths import AcPaths

    docs = tmp_path / "documents"
    car = "bmw_z4_gt3"
    track = "magione"

    # Setup files in track and generic folders
    track_opt = docs / "setups" / car / track / "autotune-result.ini"
    write_setup(track_opt, SetupValues(values={"PRESSURE_LF": 24.0}))

    gen_last = docs / "setups" / car / "generic" / "last.ini"
    write_setup(gen_last, SetupValues(values={"PRESSURE_LF": 22.0}))

    fake_paths = AcPaths(
        install_root=AC_ROOT,
        documents_root=docs,
        content_manager=None,
    )
    monkeypatch.setattr(server, "_paths", lambda: fake_paths)

    code, body = _get(client, f"/api/profiles?car={car}&track={track}")
    assert code == 200
    profiles = body["profiles"]
    assert len(profiles) == 2
    assert profiles[0]["name"] == "autotune-result.ini"
    assert profiles[0]["tag"] == "optimal"
    assert profiles[0]["folder"] == "magione"
    assert profiles[0]["values"]["PRESSURE_LF"] == 24.0

    assert profiles[1]["name"] == "last.ini"
    assert profiles[1]["tag"] == "active"
    assert profiles[1]["folder"] == "generic"


def test_profile_apply_writes_last_ini(tmp_path, monkeypatch, client) -> None:
    from acautotune.ac.setups import SetupValues, read_setup, write_setup
    from acautotune.paths import AcPaths

    docs = tmp_path / "documents"
    car = "bmw_z4_gt3"
    track = "magione"

    # Write a custom profile
    custom_profile = docs / "setups" / car / track / "my-quali.ini"
    write_setup(custom_profile, SetupValues(values={"PRESSURE_LF": 25.5}))

    fake_paths = AcPaths(
        install_root=AC_ROOT,
        documents_root=docs,
        content_manager=None,
    )
    monkeypatch.setattr(server, "_paths", lambda: fake_paths)

    code, body = _post(
        client,
        "/api/profile/apply",
        {"car": car, "track": track, "name": "my-quali.ini", "folder": track},
    )
    assert code == 200
    assert body["applied"] is True

    # Check track last.ini and generic last.ini were updated
    track_last = docs / "setups" / car / track / "last.ini"
    gen_last = docs / "setups" / car / "generic" / "last.ini"
    assert track_last.is_file()
    assert read_setup(track_last).values["PRESSURE_LF"] == 25.5
    assert gen_last.is_file()
    assert read_setup(gen_last).values["PRESSURE_LF"] == 25.5


def test_save_profile_uses_optimal_setup_as_base(tmp_path, monkeypatch, client) -> None:
    from acautotune.ac.setups import SetupValues, read_setup, write_setup
    from acautotune.paths import AcPaths

    docs = tmp_path / "documents"
    car = "bmw_z4_gt3"
    track = "magione"

    # autotune-result is present
    opt_file = docs / "setups" / car / track / "autotune-result.ini"
    write_setup(opt_file, SetupValues(values={"PRESSURE_LF": 26.0, "PRESSURE_RF": 26.0}))

    fake_paths = AcPaths(
        install_root=AC_ROOT,
        documents_root=docs,
        content_manager=None,
    )
    monkeypatch.setattr(server, "_paths", lambda: fake_paths)

    code, body = _post(
        client,
        "/api/profile",
        {"car": car, "track": track, "name": "saved-race"},
    )
    assert code == 200
    saved_path = Path(body["saved"])
    assert saved_path.is_file()
    assert read_setup(saved_path).values["PRESSURE_LF"] == 26.0


def test_optimize_from_specific_profile_sets_starting_setup(tmp_path, monkeypatch, client) -> None:
    from acautotune.ac.setups import SetupValues, read_setup, write_setup
    from acautotune.paths import AcPaths

    docs = tmp_path / "documents"
    car = "bmw_z4_gt3"
    track = "magione"

    # Custom profile with specific value
    custom_profile = docs / "setups" / car / track / "my-start.ini"
    write_setup(custom_profile, SetupValues(values={"PRESSURE_LF": 28.5}))

    fake_paths = AcPaths(
        install_root=AC_ROOT,
        documents_root=docs,
        content_manager=None,
    )
    monkeypatch.setattr(server, "_paths", lambda: fake_paths)

    calls = []
    monkeypatch.setattr(
        server.worker,
        "start_global_optimize",
        lambda state, paths, c, t, laps, starting_profile="", starting_folder="": calls.append(
            (c, t, laps, starting_profile)
        ),
    )

    code, body = _post(
        client,
        "/api/optimize",
        {"car": car, "track": track, "profile": "my-start.ini", "folder": track},
    )
    assert code == 200
    assert body["started"] is True

    # Check that last.ini was initialized to my-start.ini's values before optimize started
    track_last = docs / "setups" / car / track / "last.ini"
    assert track_last.is_file()
    assert read_setup(track_last).values["PRESSURE_LF"] == 28.5
    assert len(calls) == 1
    assert calls[0] == (car, track, 8, "my-start.ini")


def test_run_state_snapshot_includes_thought_and_step() -> None:
    from acautotune.web.state import PageState, locked

    state = PageState()
    with locked():
        state.run.thought = "Oh, the car is a bit understeer in this setup, lets adjust ARB"
        state.run.step = 3
    snapshot = state.snapshot()
    assert snapshot["run"]["thought"] == "Oh, the car is a bit understeer in this setup, lets adjust ARB"
    assert snapshot["run"]["step"] == 3


def test_run_global_optimize_end_to_end(tmp_path, monkeypatch) -> None:
    """Simulate a full optimal setup search end-to-end and verify setup generation,
    profile synchronization, lap counting, and step increments."""
    from acautotune import cli
    from acautotune.ac.setups import SetupValues, read_setup, write_setup
    from acautotune.paths import AcPaths
    from acautotune.reference.rig import Rig
    from acautotune.reference.session import DriveReport
    from acautotune.web import worker
    from acautotune.web.state import PageState

    docs = tmp_path / "documents"
    car = "bmw_z4_gt3"
    track = "magione"
    profile_name = "active-custom.ini"

    import shutil

    from acautotune.paths import discover
    real = discover()
    shutil.copytree(real.setups_root / car, docs / "setups" / car)

    # Setup initial profile
    profile_path = docs / "setups" / car / track / profile_name
    real_last = real.setups_root / car / "generic" / "last.ini"
    if real_last.is_file():
        shutil.copyfile(real_last, profile_path)
    else:
        write_setup(profile_path, SetupValues(values={"PRESSURE_LF": 24.0, "ARB_FRONT": 4.0}))

    full_log_path = Path(__file__).resolve().parents[1] / "var" / "telemetry" / "ac-20261027-214411.csv"
    if not full_log_path.is_file():
        pytest.skip("recorded reference log ac-20261027-214411.csv not present on disk")
    simulated_log = tmp_path / "simulated.csv"
    simulated_log.write_text(full_log_path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")

    class MockDriveRig:
        def __init__(self):
            self.drive_count = 0

        def wait(self, *a, **k):
            return object()

        def restart(self):
            pass

        def drive(self, laps, folder, previous, restart_expected=True, on_lap=None):
            self.drive_count += 1
            if callable(on_lap):
                for i in range(1, laps + 1):
                    on_lap(i, laps, self.drive_count * laps + i)
            return DriveReport(laps=[72000] * laps, log=simulated_log, connected=True)

        def ask(self, key, value, request):
            return {"result": "applied", "request": request}

        def close(self):
            pass

    mock_rig = MockDriveRig()
    rig_obj = Rig(
        wait=mock_rig.wait,
        restart=mock_rig.restart,
        drive=mock_rig.drive,
        ask=mock_rig.ask,
        close=mock_rig.close,
    )

    monkeypatch.setattr(cli, "_rig", rig_obj)
    monkeypatch.setattr(cli, "_STARTED_THE_GAME", False)
    monkeypatch.setattr(cli, "_start_the_game_if_asked", lambda *a, **k: True)
    monkeypatch.setattr(cli, "_wait_for_the_session", lambda *a, **k: None)
    monkeypatch.setattr(worker, "_build_the_envelope", lambda *a, **k: None)

    fake_paths = AcPaths(
        install_root=AC_ROOT,
        documents_root=docs,
        content_manager=None,
    )

    state = PageState()

    # Run the global optimize end-to-end
    worker._run_global_optimize(
        state,
        fake_paths,
        car,
        track,
        laps=8,
        starting_profile=profile_name,
        starting_folder=track,
    )

    assert state.run.running is False
    assert state.run.done is True
    assert state.run.error == ""
    assert "done" in state.run.stage
    assert state.run.best_s is not None
    # Must have completed baseline + proposals (step >= 2)
    assert state.run.step >= 2

    # Verify optimal setup file was written
    opt_file = docs / "setups" / car / track / "autotune-result.ini"
    assert opt_file.is_file(), "autotune-result.ini must be created"

    # Verify starting profile was synchronized with tuned setup
    synced = read_setup(profile_path)
    assert synced.values is not None
    assert len(synced.values) > 0


def test_chat_reset_endpoint(client) -> None:
    from acautotune.web.worker import _REPO_ROOT

    transcript = _REPO_ROOT / "var" / "agent" / "web__bmw_z4_gt3__magione.json"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text(
        json.dumps({"messages": [{"role": "user", "content": "hi"}]}),
        encoding="utf-8",
    )
    assert transcript.is_file()

    status, body = _post(
        client,
        "/api/chat/reset",
        {"car": "bmw_z4_gt3", "track": "magione"},
    )
    assert status == 200
    assert body.get("reset") is True
    assert not transcript.is_file()


def test_chat_history_includes_model_info(client) -> None:
    status, body = _get(client, "/api/chat/history?car=bmw_z4_gt3&track=magione")
    assert status == 200
    assert "model" in body
    assert "chain" in body
    assert isinstance(body["chain"], list)
    assert len(body["chain"]) > 0


def test_poll_loop_keeps_state_variable_in_scope(client) -> None:
    conn = HTTPConnection("127.0.0.1", client.server_port)
    conn.request("GET", "/")
    response = conn.getresponse()
    text = response.read().decode("utf-8")
    conn.close()
    assert response.status == 200
    assert "async function poll() {\n  let s = null;\n  try {\n    s = await getJSON(\"/api/state\");" in text
    assert "((s.run && s.run.running) || (s.chat && s.chat.thinking))" in text

