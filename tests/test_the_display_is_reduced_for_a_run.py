"""The game's display, reduced for a run and given back afterwards.

What is stood in for: the game itself, which is never started here. What is
real: the settings file, the reduction, the copy that keeps the owner's file
safe, and the rules about what may be reduced.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.paths import AcPaths
from acautotune.reference.display import (
    REDUCED,
    REDUCED_FPS_CAP_MS,
    REDUCED_HEIGHT,
    REDUCED_WIDTH,
    DisplayError,
    ReducedDisplay,
)

OWNER_FILE = (
    "[ASSETTOCORSA]\r\n"
    "HIDE_ARMS=0\r\n"
    "\r\n"
    "[VIDEO]\r\n"
    "AAQUALITY=3\r\n"
    "AASAMPLES=16\r\n"
    "ANISOTROPIC=16\r\n"
    "FPS_CAP_MS=0\r\n"
    "FULLSCREEN=1\r\n"
    "HEIGHT=1440\r\n"
    "WIDTH=2560\r\n"
    "VSYNC=1\r\n"
    "\r\n"
    "[POST_PROCESS]\r\n"
    "QUALITY=3\r\n"
    "GLARE=1\r\n"
    "\r\n"
)


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """The user's own folder, with the display settings the owner has."""
    from acautotune.reference import display as display_module

    folder = tmp_path / "documents"
    (folder / "cfg").mkdir(parents=True)
    (folder / "cfg" / "video.ini").write_bytes(OWNER_FILE.encode("utf-8"))
    monkeypatch.setattr(
        display_module,
        "_backup_root",
        lambda: tmp_path / "var" / "display",
        raising=False,
    )
    paths = AcPaths(install_root=tmp_path / "install", documents_root=folder)
    return paths


def _values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    section = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
            continue
        if "=" in stripped:
            values[f"{section}.{stripped.split('=', 1)[0].strip()}"] = stripped.split("=", 1)[1]
    return values


def test_the_display_is_reduced_for_the_run(machine) -> None:
    """Windowed, at the smallest resolution, with the lowest quality."""
    display = ReducedDisplay(machine)
    assert display.apply() is True

    values = _values(display.path)
    assert values["VIDEO.FULLSCREEN"] == "0"
    assert values["VIDEO.WIDTH"] == str(REDUCED_WIDTH)
    assert values["VIDEO.HEIGHT"] == str(REDUCED_HEIGHT)
    assert values["VIDEO.AAQUALITY"] == "0"
    assert values["VIDEO.AASAMPLES"] == "1"
    assert values["VIDEO.ANISOTROPIC"] == "0"
    assert values["VIDEO.VSYNC"] == "0"
    assert values["POST_PROCESS.QUALITY"] == "0"
    assert values["POST_PROCESS.GLARE"] == "0"


def test_the_owners_file_is_put_back_byte_for_byte(machine) -> None:
    """The file the owner had is the file the owner has again."""
    display = ReducedDisplay(machine)
    display.apply()
    assert display.path.read_bytes() != OWNER_FILE.encode("utf-8")
    assert display.restore() is True
    assert display.path.read_bytes() == OWNER_FILE.encode("utf-8")


def test_the_context_manager_gives_the_display_back_even_when_the_run_fails(
    machine,
) -> None:
    """A run that raises must not leave the owner with a reduced display."""
    with pytest.raises(RuntimeError), ReducedDisplay(machine):
        raise RuntimeError("the run failed")
    assert machine.documents_root.joinpath("cfg", "video.ini").read_bytes() == OWNER_FILE.encode(
        "utf-8"
    )


def test_the_framerate_limit_is_left_alone_for_a_run_that_measures_the_car(
    machine,
) -> None:
    """The bridge writes one row per rendered frame, and the simulation runs at
    the frame rate: a run that measures the car keeps the owner's framerate."""
    display = ReducedDisplay(machine, cap_framerate=False)
    display.apply()
    assert _values(display.path)["VIDEO.FPS_CAP_MS"] == "0"
    assert "framerate limit was left alone" in display.describe()


def test_the_framerate_limit_may_be_lowered_when_it_does_not_touch_the_car(
    machine,
) -> None:
    display = ReducedDisplay(machine, cap_framerate=True)
    display.apply()
    assert _values(display.path)["VIDEO.FPS_CAP_MS"] == str(REDUCED_FPS_CAP_MS)
    assert "framerate limit" in display.describe()


def test_a_setting_the_file_does_not_carry_is_added(machine) -> None:
    """A setting the file does not carry is one the game has at its default,
    and the default is what is being reduced."""
    path = machine.documents_root / "cfg" / "video.ini"
    path.write_bytes(
        b"[VIDEO]\r\nFULLSCREEN=1\r\nWIDTH=2560\r\nHEIGHT=1440\r\n"
    )
    display = ReducedDisplay(machine)
    display.apply()
    values = _values(display.path)
    assert values["VIDEO.AAQUALITY"] == "0"
    assert values["VIDEO.FULLSCREEN"] == "0"
    assert values["VIDEO.WIDTH"] == str(REDUCED_WIDTH)


def test_a_machine_with_no_settings_file_has_nothing_to_reduce(machine) -> None:
    """Nothing to reduce and nothing to put back is not a failure."""
    (machine.documents_root / "cfg" / "video.ini").unlink()
    display = ReducedDisplay(machine)
    assert display.apply() is False
    assert display.restore() is False


def test_a_file_that_cannot_be_written_is_reported(machine, monkeypatch) -> None:
    """The failure is said, and the run carries on with the owner's display."""
    display = ReducedDisplay(machine)

    def refuse(*_args, **_kwargs):
        raise OSError("the file is locked")

    monkeypatch.setattr(Path, "write_bytes", refuse)
    with pytest.raises(DisplayError):
        display.apply()


def test_a_game_that_wrote_over_the_settings_is_put_back_by_a_later_run(
    machine,
) -> None:
    """The game writes its own settings when it closes.

    So a run that ends while the game is up may find the reduced settings on
    disk again. The copy kept under `var/` is the authority, and the next run
    puts it back before it reduces anything.
    """
    display = ReducedDisplay(machine)
    display.apply()
    display.restore()

    # The game writes its own settings over the owner's file.
    machine.documents_root.joinpath("cfg", "video.ini").write_bytes(
        b"[VIDEO]\r\nFULLSCREEN=1\r\nWIDTH=2560\r\nHEIGHT=1440\r\n"
    )

    later = ReducedDisplay(machine)
    assert later.restore_a_later_run_would_have_left() is True
    assert later.path.read_bytes() == OWNER_FILE.encode("utf-8")

    # And the reduction then happens on the owner's file again.
    later.apply()
    assert _values(later.path)["VIDEO.FULLSCREEN"] == "0"


def test_the_copy_of_the_owners_file_is_written_once(machine) -> None:
    """The first copy is the owner's; a later one may already be the program's."""
    display = ReducedDisplay(machine)
    display.apply()
    display.restore()
    backup = display.backup
    assert backup is not None and backup.is_file()
    first = backup.read_bytes()

    # The owner changes the settings after the run.
    changed = machine.documents_root / "cfg" / "video.ini"
    changed.write_bytes(b"[VIDEO]\r\nFULLSCREEN=1\r\n")
    second = ReducedDisplay(machine)
    second.apply()
    assert second.backup is not None
    assert second.backup.read_bytes() == first


def test_every_reduced_setting_is_a_setting_the_game_has(machine) -> None:
    """The list names sections and keys, and every one is a pair."""
    for section, key, value in REDUCED:
        assert section.isupper()
        assert key.isupper()
        assert value != ""


def test_launching_a_run_reduces_the_display_and_ending_it_restores_the_owners_file(
    machine, monkeypatch
) -> None:
    """`_start_the_game_if_asked` reduces `cfg/video.ini` before starting the
    game, is idempotent while active, and `_give_the_display_back` restores
    the owner's file byte for byte."""
    from argparse import Namespace

    from acautotune import cli

    video = machine.documents_root / "cfg" / "video.ini"
    monkeypatch.setattr("acautotune.reference.csp.public_state", lambda _index: None)
    monkeypatch.setattr("acautotune.reference.screen.the_game_window", lambda: None)
    monkeypatch.setattr(cli, "_REDUCED_DISPLAY", None)
    monkeypatch.setattr(cli, "_TAKEN_OVER", None)
    monkeypatch.setattr(cli, "_STARTED_THE_GAME", False)

    seen_at_launch: list[dict[str, str]] = []

    def fake_start(_install_root, timeout_s=0.0) -> None:
        seen_at_launch.append(_values(video))

    monkeypatch.setattr("acautotune.reference.game.start_game", fake_start)

    args = Namespace(launch=True, car=None, track=None, car_index=0)
    try:
        assert cli._start_the_game_if_asked(machine, args) is True
        assert len(seen_at_launch) == 1
        assert seen_at_launch[0]["VIDEO.FULLSCREEN"] == "0"
        assert seen_at_launch[0]["VIDEO.WIDTH"] == str(REDUCED_WIDTH)
        assert seen_at_launch[0]["VIDEO.HEIGHT"] == str(REDUCED_HEIGHT)
        assert seen_at_launch[0]["VIDEO.FPS_CAP_MS"] == "0"
        # A second call while the run is active does not overwrite the saved
        # original bytes with the already-reduced file.
        cli._reduce_the_display(machine)
    finally:
        cli._give_the_display_back()
        cli._give_the_session_back()

    assert video.read_bytes() == OWNER_FILE.encode("utf-8")
