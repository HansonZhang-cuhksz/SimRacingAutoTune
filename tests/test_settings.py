"""Tests for the patch's own settings, read from the machine."""

from __future__ import annotations

from pathlib import Path

from acautotune.reference.settings import (
    car_runs_patch_physics,
    custom_ai,
    extended_physics,
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_the_users_copy_wins_over_the_games_copy(tmp_path: Path) -> None:
    """The user changes a setting by editing their own copy of the file."""
    install = tmp_path / "install"
    documents = tmp_path / "documents"
    _write(
        install / "extension" / "config" / "general.ini",
        "[PHYSICS_EXPERIMENTS]\nEXTENDED_PHYSICS=0\n",
    )
    _write(
        documents / "cfg" / "extension" / "general.ini",
        "[PHYSICS_EXPERIMENTS]\nEXTENDED_PHYSICS=1\n",
    )

    switch = extended_physics(install, documents)

    assert switch.value is True
    assert switch.source == documents / "cfg" / "extension" / "general.ini"
    assert switch.override == documents / "cfg" / "extension" / "general.ini"


def test_the_games_copy_is_in_force_where_the_user_declares_nothing(tmp_path: Path) -> None:
    install = tmp_path / "install"
    documents = tmp_path / "documents"
    _write(
        install / "extension" / "config" / "general.ini",
        "[PHYSICS_EXPERIMENTS]\nEXTENDED_PHYSICS=1\n",
    )
    _write(documents / "cfg" / "extension" / "general.ini", "[PHYSICS_EXPERIMENTS]\n")

    switch = extended_physics(install, documents)

    assert switch.value is True
    assert switch.source == install / "extension" / "config" / "general.ini"


def test_a_setting_neither_copy_declares_is_off(tmp_path: Path) -> None:
    """The patch ships every switch off, so an absent one is off."""
    switch = extended_physics(tmp_path / "install", tmp_path / "documents")

    assert switch.value is False
    assert switch.source == tmp_path / "install" / "extension" / "config" / "general.ini"


def test_the_custom_ai_switch_is_read_from_its_own_file(tmp_path: Path) -> None:
    install = tmp_path / "install"
    documents = tmp_path / "documents"
    _write(
        install / "extension" / "config" / "new_behaviour.ini",
        "[CUSTOM_AI]\nENABLED=1\n",
    )

    switch = custom_ai(install, documents)

    assert switch.value is True
    assert switch.source == install / "extension" / "config" / "new_behaviour.ini"


def test_the_description_says_where_the_value_came_from(tmp_path: Path) -> None:
    install = tmp_path / "install"
    documents = tmp_path / "documents"
    _write(
        install / "extension" / "config" / "general.ini",
        "[PHYSICS_EXPERIMENTS]\nEXTENDED_PHYSICS=0\n",
    )

    switch = extended_physics(install, documents)

    assert "off" in switch.description
    assert "general.ini" in switch.description


def test_a_car_marked_extended_carries_the_patchs_own_physics() -> None:
    """The car's own data says which physics it runs, whatever the switch says."""
    assert car_runs_patch_physics("extended-2") is True
    assert car_runs_patch_physics("extended-0") is True
    assert car_runs_patch_physics("1") is False
    assert car_runs_patch_physics(None) is False
