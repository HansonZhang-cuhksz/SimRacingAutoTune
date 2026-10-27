"""Tests for the channel the program writes the car's controls into, and for
the patch's Lua app that applies them."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.reference import channel
from acautotune.reference.csp import Controls
from acautotune.reference.lua import APP_NAME, state


def test_the_controls_are_written_and_read_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What the program writes is what the in-game app reads."""
    monkeypatch.setattr(channel, "CHANNEL_FILE", tmp_path / "controls.txt")

    channel.write(Controls(steer=-0.25, gas=1.0, brake=0.0, clutch=0.0, handbrake=0.0))

    read = channel.read()
    assert read is not None
    assert read["steer"] == pytest.approx(-0.25)
    assert read["gas"] == pytest.approx(1.0)
    assert read["brake"] == pytest.approx(0.0)


def test_a_channel_that_is_not_there_yet_reads_as_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(channel, "CHANNEL_FILE", tmp_path / "controls.txt")

    assert channel.read() is None


def test_a_channel_with_the_wrong_number_of_numbers_reads_as_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(channel, "CHANNEL_FILE", tmp_path / "controls.txt")
    (tmp_path / "controls.txt").write_text("0.1 0.2\n", encoding="utf-8")

    assert channel.read() is None


def test_the_app_the_project_ships_is_the_one_the_game_has(tmp_path: Path) -> None:
    """The app in the game is compared with the app this project ships."""
    install = tmp_path / "assettocorsa"
    app = install / "apps" / "lua" / APP_NAME
    app.mkdir(parents=True)
    (app / "manifest.ini").write_text("[ABOUT]\nVERSION = 1.0\n", encoding="utf-8")

    found = state(install)

    assert found.installed == "1.0"
    assert found.path is not None
    assert "is installed" not in found.description


def test_a_game_with_no_app_says_where_the_app_has_to_go(tmp_path: Path) -> None:
    found = state(tmp_path / "assettocorsa")

    assert found.installed is None
    assert found.path is None
    assert "apps" in found.description
