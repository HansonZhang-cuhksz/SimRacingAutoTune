"""Tests for the native desktop GUI (Tkinter).

Verifies that the desktop GUI initializes cleanly, loads cars and tracks from
the catalog, inspects and edits setup parameters with car-defined legal boundaries,
manages profiles, syncs state with the background worker, and handles chat.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune import cli
from acautotune.ac.setups import read_setup
from acautotune.gui.app import AcAutoTuneApp
from acautotune.paths import discover
from acautotune.web.state import locked

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


@pytest.fixture(scope="session")
def app():
    """Create a headless-safe AcAutoTuneApp instance for the test session."""
    instance = AcAutoTuneApp()
    instance.update()
    yield instance
    instance._on_close()


def test_desktop_gui_initializes_and_discovers_catalog(app: AcAutoTuneApp) -> None:
    assert len(app.catalog.cars) > 0
    assert len(app.catalog.tracks) > 0
    assert app.current_car_id != ""
    assert app.current_track_id != ""
    assert len(app.param_bounds) > 0
    # Ensure tabs exist
    assert "TYRES" in app.tab_frames
    assert "SUSPENSIONS" in app.tab_frames


def test_desktop_gui_parameters_rendered_with_legal_bounds(app: AcAutoTuneApp) -> None:
    # Ensure param vars are loaded
    assert len(app.param_vars) > 0
    if "PRESSURE_LF" in app.param_vars:
        param = app.param_bounds["PRESSURE_LF"]
        val = float(app.param_vars["PRESSURE_LF"].get())
        assert param.minimum <= val <= param.maximum

    if "ARB_FRONT" in app.param_vars:
        param = app.param_bounds["ARB_FRONT"]
        assert param.stores_click_index is True
        val = float(app.param_vars["ARB_FRONT"].get())
        assert param.is_legal(val)


def test_desktop_gui_parameter_validation_and_unsaved_indicator(app: AcAutoTuneApp) -> None:
    if "PRESSURE_LF" not in app.param_vars:
        pytest.skip("PRESSURE_LF not on this car")

    param = app.param_bounds["PRESSURE_LF"]
    orig_val = app.param_vars["PRESSURE_LF"].get()

    # Modify within legal range
    orig_float = float(orig_val)
    step = param.step if param.step > 0 else 1.0
    new_float = orig_float + step if orig_float + step <= param.maximum else orig_float - step
    new_legal_val = f"{new_float:g}"
    app.param_vars["PRESSURE_LF"].set(new_legal_val)
    assert app.current_values["PRESSURE_LF"] == new_float
    valid, _ = app._validate_all_values()
    assert valid is True
    assert "* Unsaved Changes" in app.lbl_unsaved.cget("text")

    # Modify outside legal range (e.g. 999.0)
    app.param_vars["PRESSURE_LF"].set("999.0")
    valid, err = app._validate_all_values()
    assert valid is False
    assert "PRESSURE_LF" in err

    # Restore original
    app.param_vars["PRESSURE_LF"].set(orig_val)


def test_desktop_gui_apply_to_game(app: AcAutoTuneApp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    # Set up temporary setups directory with copied car setups
    temp_setups = tmp_path / "setups"
    shutil.copytree(
        discover().setups_root / app.current_car_id,
        temp_setups / app.current_car_id,
    )

    fake_paths = type("Paths", (), {
        "install_root": app.paths.install_root,
        "setups_root": temp_setups,
        "documents_root": tmp_path,
        "content_manager": None,
    })()
    app.paths = fake_paths

    monkeypatch.setattr("tkinter.messagebox.showinfo", lambda *a, **k: None)
    monkeypatch.setattr("tkinter.messagebox.showerror", lambda *a, **k: pytest.fail(f"showerror called: {a}"))

    app._apply_to_game()
    last_file = temp_setups / app.current_car_id / app.current_track_id / "last.ini"
    assert last_file.is_file(), "last.ini must be created"
    setup = read_setup(last_file)
    assert len(setup.values) > 0


def test_desktop_gui_poll_state_syncs_run_and_chat(app: AcAutoTuneApp) -> None:
    # Simulate background optimization run updates
    with locked():
        app.state.run.running = True
        app.state.run.stage = "Stint 2: lap 3 of 4"
        app.state.run.counted = 7
        app.state.run.thought = "Setup change applied: ARB_FRONT: 4 -> 2"

    app._poll_state()

    assert "Stint 2: lap 3 of 4" in app.lbl_run_stage.cget("text")
    assert "7 laps" in app.lbl_run_count.cget("text")
    assert "Setup change applied" in app.lbl_run_thought.cget("text")

    # Simulate run completion
    with locked():
        app.state.run.running = False
        app.state.run.done = True
        app.state.run.stage = "done"
        app.state.run.best_s = 71.234
        app.state.run.certificate = "confirmed"

    app._poll_state()
    assert "71.234" in app.lbl_run_result.cget("text")
    assert "confirmed" in app.lbl_run_result.cget("text")

    # Simulate chat updates
    with locked():
        app.state.chat.said.append({"who": "mechanic", "text": "Hot pressures settled at 27.8 psi."})

    app._poll_state()
    log_content = app.chat_log.get("1.0", "end")
    assert "Hot pressures settled at 27.8 psi." in log_content


def test_cli_gui_command_defaults_to_local_gui(monkeypatch: pytest.MonkeyPatch) -> None:
    called = []
    from acautotune.gui import app as gui_app
    from acautotune.web import server as web_server

    monkeypatch.setattr(gui_app, "main", lambda: called.append("desktop") or 0)
    monkeypatch.setattr(web_server, "main", lambda: called.append("web") or 0)

    # Without --web -> runs desktop GUI
    code = cli.main(["gui"])
    assert code == 0
    assert called == ["desktop"]

    # With --web -> runs web server
    called.clear()
    code = cli.main(["gui", "--web"])
    assert code == 0
    assert called == ["web"]


def test_desktop_gui_stop_button_interaction(app: AcAutoTuneApp) -> None:
    # Initially idle: optimize button is normal, stop button is disabled
    with locked():
        app.state.run.running = False
        app.state.run.stop_requested = False
    app._poll_state()
    assert str(app.btn_stop["state"]) == "disabled"
    assert str(app.btn_optimize["state"]) == "normal"

    # When optimization starts: stop button is enabled, optimize button is disabled
    with locked():
        app.state.run.running = True
        app.state.run.stage = "Stint 1 (baseline)"
    app._poll_state()
    assert str(app.btn_stop["state"]) == "normal"
    assert str(app.btn_optimize["state"]) == "disabled"

    # User clicks stop button: invokes _stop_optimize
    app._stop_optimize()
    assert app.state.run.stop_requested is True
    assert "stopping" in app.lbl_run_stage.cget("text").lower()


def test_desktop_gui_add_and_delete_setup_lifecycle(
    app: AcAutoTuneApp, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    # Prepare isolated test setups directory
    test_setups = tmp_path / "setups"
    shutil.copytree(
        discover().setups_root / app.current_car_id,
        test_setups / app.current_car_id,
    )

    fake_paths = type("Paths", (), {
        "install_root": app.paths.install_root,
        "setups_root": test_setups,
        "documents_root": tmp_path,
        "content_manager": None,
    })()
    app.paths = fake_paths

    # Verify UI widgets exist
    assert hasattr(app, "btn_add_setup")
    assert hasattr(app, "btn_delete_setup")
    assert hasattr(app, "menu_profile")

    # 1. Add setup with track scope
    created_path = app.add_setup("test-quali-tune", folder=app.current_track_id)
    assert created_path.is_file()
    assert created_path.name == "test-quali-tune.ini"
    assert created_path.parent == test_setups / app.current_car_id / app.current_track_id
    assert app.current_profile_name == "test-quali-tune.ini"

    # Verify it is in tree_profiles
    tree_items = [app.tree_profiles.item(item_id)["text"] for item_id in app.tree_profiles.get_children()]
    assert "test-quali-tune.ini" in tree_items

    # 2. Add setup with generic scope and use_default=True
    gen_path = app.add_setup("test-default-base", folder="generic", use_default=True)
    assert gen_path.is_file()
    assert gen_path.name == "test-default-base.ini"
    assert gen_path.parent == test_setups / app.current_car_id / "generic"

    tree_items = [app.tree_profiles.item(item_id)["text"] for item_id in app.tree_profiles.get_children()]
    assert "test-default-base.ini" in tree_items

    # 3. Guard against deleting last.ini (Rule R8 / AC integrity)
    with pytest.raises(ValueError, match="last.ini"):
        app.delete_setup("last.ini", folder=app.current_track_id)
    assert (test_setups / app.current_car_id / app.current_track_id / "last.ini").is_file()

    # 4. Delete custom setup
    success = app.delete_setup("test-quali-tune.ini", folder=app.current_track_id)
    assert success is True
    assert not created_path.is_file()

    tree_items_after = [app.tree_profiles.item(item_id)["text"] for item_id in app.tree_profiles.get_children()]
    assert "test-quali-tune.ini" not in tree_items_after

    # 5. Delete non-existent setup raises FileNotFoundError
    with pytest.raises(FileNotFoundError):
        app.delete_setup("non-existent-profile.ini", folder=app.current_track_id)

