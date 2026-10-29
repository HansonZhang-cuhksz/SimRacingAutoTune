"""Tests for what stands between the program and a driven lap."""

from __future__ import annotations

from pathlib import Path

from acautotune.reference.lua import APP_NAME, APPS_FOLDER, OFF_FOLDER, LuaState
from acautotune.reference.readiness import Readiness
from acautotune.reference.settings import Switch
from acautotune.telemetry.bridge_check import BridgeCheck


def _switch(name: str = "the patch's own physics for every car") -> Switch:
    return Switch(
        name=name,
        value=True,
        source=Path("general.ini"),
        override=Path("general.ini"),
    )


def _bridge(ok: bool = True) -> BridgeCheck:
    return BridgeCheck(
        path=Path("actelemetry.py"),
        version="0.4.0",
        ok=ok,
        rows=5,
        columns=142,
        detail="" if ok else "the bridge refused to load",
    )


def _app(installed: str | None, expected: str | None, moved_aside: bool = False) -> LuaState:
    path = Path("apps") / "lua" / APP_NAME / "manifest.ini"
    if installed is None:
        path = None
    return LuaState(
        expected=expected,
        installed=installed,
        path=path,
        moved_aside=moved_aside,
    )


def _readiness(
    app: LuaState,
    bridge: BridgeCheck | None = None,
    installed: str | None = "0.5.0",
    expected: str | None = "0.5.0",
    drive_button: Path | None = Path("var") / "drive-button.png",
) -> Readiness:
    return Readiness(
        app=app,
        bridge=bridge if bridge is not None else _bridge(),
        physics=_switch(),
        custom_ai=_switch("the patch's custom-AI interface"),
        bridge_version=installed,
        bridge_expected=expected,
        drive_button=drive_button,
    )


def test_everything_in_place_means_the_car_can_drive() -> None:
    state = _readiness(_app(installed="2.0", expected="2.0"))

    assert state.ready is True
    assert state.reasons == ()
    assert "can drive" in state.description


def test_a_missing_app_is_refused_with_the_place_it_belongs() -> None:
    state = _readiness(_app(installed=None, expected="2.0"))

    assert state.ready is False
    assert len(state.reasons) == 1
    reason = state.reasons[0]
    assert str(APPS_FOLDER / APP_NAME) in reason
    assert "acautotune telemetry" in reason


def test_an_app_the_patch_moved_aside_is_refused() -> None:
    """The patch moves an app aside when it has stopped the game."""
    state = _readiness(_app(installed="1.0", expected="2.0", moved_aside=True))

    assert state.ready is False
    assert "moved aside" in state.reasons[0]


def test_an_older_app_is_refused_and_the_versions_are_named() -> None:
    state = _readiness(_app(installed="1.0", expected="2.0"))

    assert state.ready is False
    reason = state.reasons[0]
    assert "1.0" in reason
    assert "2.0" in reason


def test_a_bridge_that_does_not_work_is_refused() -> None:
    """A stint whose laps cannot be measured is a stint lost."""
    state = _readiness(_app(installed="2.0", expected="2.0"), bridge=_bridge(ok=False))

    assert state.ready is False
    assert "bridge" in state.reasons[0]


def test_every_reason_is_given_at_once() -> None:
    state = _readiness(
        _app(installed=None, expected="2.0", moved_aside=True),
        bridge=_bridge(ok=False),
    )

    assert state.ready is False
    assert len(state.reasons) == 2


def test_a_bridge_that_is_not_the_one_the_tool_was_written_against_is_refused() -> None:
    """The change of the setup travels through the bridge, so a build that is
    behind cannot carry it."""
    state = _readiness(
        _app(installed="2.0", expected="2.0"), installed="0.4.0", expected="0.5.0"
    )

    assert state.ready is False
    reason = state.reasons[0]
    assert "0.4.0" in reason
    assert "0.5.0" in reason
    assert "Content Manager" in reason


def test_the_reason_names_the_zip_to_install() -> None:
    """The reason names the file, so the owner does not have to look for it."""
    state = _readiness(
        _app(installed="2.0", expected="2.0"), installed="0.5.0", expected="0.6.0"
    )
    state = Readiness(
        app=state.app,
        bridge=state.bridge,
        physics=state.physics,
        custom_ai=state.custom_ai,
        bridge_version=state.bridge_version,
        bridge_expected=state.bridge_expected,
        bridge_zip_name="ac-telemetry-0.6.0.zip",
    )

    reason = state.reasons[0]

    assert "ac-telemetry-0.6.0.zip" in reason
    assert "dist folder" in reason


def test_the_notes_say_what_is_in_force() -> None:
    state = _readiness(_app(installed="2.0", expected="2.0"))

    notes = state.notes()

    assert len(notes) == 3
    assert any("on" in note for note in notes)
    assert any("presses" in note for note in notes)


def test_the_folder_the_patch_moves_the_app_to_is_named() -> None:
    """The tool says where the app goes, so the owner can put it there."""
    assert OFF_FOLDER.parts == ("apps", "lua-off")


def test_a_car_with_no_setup_on_disk_is_refused_before_a_stint() -> None:
    """The loop changes a setup the game keeps. With none on disk there is
    nothing to change, and finding that out after the laps were driven wastes
    the drive."""
    state = Readiness(
        app=_app(installed="2.0", expected="2.0"),
        bridge=_bridge(),
        physics=_switch(),
        custom_ai=_switch("the patch's custom-AI interface"),
        bridge_version="0.5.0",
        bridge_expected="0.5.0",
        setup_file=None,
        car_id="bmw_z4_gt3",
        drive_button=Path("var") / "drive-button.png",
    )

    assert state.ready is False
    reason = state.reasons[0]
    assert "bmw_z4_gt3" in reason
    assert "acautotune setups" in reason


def test_a_setup_on_disk_stands_in_the_way_of_nothing() -> None:
    state = Readiness(
        app=_app(installed="2.0", expected="2.0"),
        bridge=_bridge(),
        physics=_switch(),
        custom_ai=_switch("the patch's custom-AI interface"),
        bridge_version="0.5.0",
        bridge_expected="0.5.0",
        setup_file=Path("setups") / "bmw_z4_gt3" / "generic" / "last.ini",
        car_id="bmw_z4_gt3",
        drive_button=Path("var") / "drive-button.png",
    )

    assert state.ready is True


def test_a_telemetry_folder_that_cannot_be_written_is_refused() -> None:
    """The laps are written into that folder, so a stint driven into it would
    be lost."""
    folder = Path("var") / "telemetry"
    state = Readiness(
        app=_app(installed="2.0", expected="2.0"),
        bridge=_bridge(),
        physics=_switch(),
        custom_ai=_switch("the patch's custom-AI interface"),
        bridge_version="0.5.0",
        bridge_expected="0.5.0",
        telemetry_folder=folder,
        telemetry_writable=False,
        drive_button=Path("var") / "drive-button.png",
    )

    assert state.ready is False
    reason = state.reasons[0]
    assert str(folder) in reason
    assert "lost" in reason


def test_a_writable_telemetry_folder_stands_in_the_way_of_nothing(tmp_path: Path) -> None:
    state = Readiness(
        app=_app(installed="2.0", expected="2.0"),
        bridge=_bridge(),
        physics=_switch(),
        custom_ai=_switch("the patch's custom-AI interface"),
        bridge_version="0.5.0",
        bridge_expected="0.5.0",
        telemetry_folder=tmp_path,
        telemetry_writable=True,
        drive_button=Path("var") / "drive-button.png",
    )

    assert state.ready is True


def test_a_drive_button_with_no_picture_is_refused() -> None:
    """The program presses the button to start a session, so without its
    picture it cannot start one by itself."""
    state = Readiness(
        app=_app(installed="2.0", expected="2.0"),
        bridge=_bridge(),
        physics=_switch(),
        custom_ai=_switch("the patch's custom-AI interface"),
        bridge_version="0.5.0",
        bridge_expected="0.5.0",
        setup_file=Path("setups") / "bmw_z4_gt3" / "generic" / "last.ini",
        car_id="bmw_z4_gt3",
    )

    assert state.ready is False
    reason = state.reasons[0]
    assert "drive-button --capture" in reason
    assert "Drive" in reason


def test_a_drive_button_with_a_picture_is_not_a_reason() -> None:
    """With the picture there, the program presses the button itself."""
    state = Readiness(
        app=_app(installed="2.0", expected="2.0"),
        bridge=_bridge(),
        physics=_switch(),
        custom_ai=_switch("the patch's custom-AI interface"),
        bridge_version="0.5.0",
        bridge_expected="0.5.0",
        setup_file=Path("setups") / "bmw_z4_gt3" / "generic" / "last.ini",
        car_id="bmw_z4_gt3",
        drive_button=Path("var") / "drive-button.png",
    )

    assert state.ready is True
    assert any("presses" in note for note in state.notes())


def test_the_write_probe_writes_and_cleans_up(tmp_path: Path) -> None:
    """Asking the operating system for permission is not the same question as
    writing a file, so the check writes one."""
    from acautotune.reference.readiness import _can_write

    folder = tmp_path / "logs"

    assert _can_write(folder) is True
    assert folder.is_dir()
    assert list(folder.iterdir()) == []


def test_a_folder_that_cannot_be_created_is_not_writable(tmp_path: Path) -> None:
    from acautotune.reference.readiness import _can_write

    # a file where the folder should be: the folder cannot be made
    blocker = tmp_path / "logs"
    blocker.write_text("not a folder", encoding="utf-8")

    assert _can_write(blocker / "deeper") is False
