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


def test_a_change_of_the_setup_is_asked_for_and_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the program asks for is what the in-game app reads."""
    monkeypatch.setattr(channel, "SETUP_FILE", tmp_path / "setup.txt")

    channel.write_setup_request("ARB_FRONT", 4.0, 3)

    asked = channel.read_setup_request()
    assert asked is not None
    assert asked["key"] == "ARB_FRONT"
    assert float(asked["value"]) == pytest.approx(4.0)
    assert int(asked["request"]) == 3


def test_a_request_left_by_an_earlier_run_is_taken_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app applies a request whose number it has not seen, so one left in
    the file by a killed run is applied when the next game starts. Measured on
    this machine: a damper change from an earlier session was applied to a run
    that only searched the pressures."""
    monkeypatch.setattr(channel, "SETUP_FILE", tmp_path / "setup.txt")
    channel.write_setup_request("DAMP_REBOUND_RR", 10621.0, 7)

    channel.clear_setup_request()

    asked = channel.read_setup_request()
    assert asked is not None
    assert asked["key"] == ""
    assert int(asked["request"]) == 0


def test_the_answer_of_the_app_is_read_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(channel, "SETUP_RESULT_FILE", tmp_path / "setup-result.txt")

    assert channel.read_setup_result() is None

    (tmp_path / "setup-result.txt").write_text(
        "request=3\nresult=ok\nvalue=4\n", encoding="utf-8"
    )

    answer = channel.read_setup_result()
    assert answer is not None
    assert answer["result"] == "ok"
    assert float(answer["request"]) == pytest.approx(3.0)
