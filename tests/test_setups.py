"""Tests for reading and writing saved setups."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car
from acautotune.ac.setups import (
    SetupError,
    diff,
    list_setups,
    nudge,
    physical_value,
    read_setup,
    set_physical,
    write_setup,
)

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
DOCS_ROOT = Path(r"C:\Users\zshha\OneDrive\ドキュメント\Assetto Corsa")
HAS_AC = (AC_ROOT / "content" / "cars").is_dir()
HAS_SETUP = (DOCS_ROOT / "setups" / "bmw_z4_gt3" / "generic" / "last.ini").is_file()

pytestmark = pytest.mark.skipif(not HAS_SETUP, reason="no saved setup on this machine")


@pytest.fixture(scope="module")
def z4():
    return read_car(AC_ROOT, "bmw_z4_gt3")


@pytest.fixture(scope="module")
def saved(z4):
    return read_setup(DOCS_ROOT / "setups" / "bmw_z4_gt3" / "generic" / "last.ini")


def test_reads_the_adjustments_of_a_real_setup(saved) -> None:
    """The values are the driver's, so the shape is checked, not the numbers.

    The driver changes the setup between sessions -- that is what the tool
    is for -- so a test that asserts a particular mark breaks the moment
    the tool is used for what it is for.
    """
    assert saved.model == "bmw_z4_gt3"
    assert saved.get("PRESSURE_LF") is not None
    assert saved.get("ARB_FRONT") is not None
    assert saved.get("SPRING_RATE_LF") is not None


def test_keeps_metadata_separate_from_adjustments(saved) -> None:
    assert "CAR" in saved.metadata
    assert "MODEL=bmw_z4_gt3" in saved.metadata["CAR"]
    assert "__EXT_PATCH" in saved.metadata
    assert "CAR" not in saved.values


def test_round_trips_through_a_write(tmp_path, saved) -> None:
    path = write_setup(tmp_path / "out.ini", saved)
    again = read_setup(path)
    assert again.values == saved.values
    assert again.metadata == saved.metadata
    assert again.model == saved.model


def test_a_setup_written_back_is_the_same_file_byte_for_byte(tmp_path, saved) -> None:
    """A setup the driver keeps is a document, and the tool edits it rather
    than rebuilding it."""
    source = DOCS_ROOT / "setups" / "bmw_z4_gt3" / "generic" / "last.ini"
    target = write_setup(tmp_path / "out.ini", saved)

    assert target.read_bytes() == source.read_bytes()


def test_a_change_leaves_the_rest_of_the_file_alone(tmp_path, saved) -> None:
    """Only the one adjustment that was changed is different."""
    source = DOCS_ROOT / "setups" / "bmw_z4_gt3" / "generic" / "last.ini"
    original = source.read_text(encoding="utf-8").splitlines()

    changed = saved.with_value("ARB_FRONT", 7)
    target = write_setup(tmp_path / "out.ini", changed)
    written = target.read_text(encoding="utf-8").splitlines()

    assert len(written) == len(original)
    differing = [
        index
        for index, (left, right) in enumerate(zip(original, written, strict=True))
        if left != right
    ]
    assert len(differing) == 1, f"more than the one line changed: {differing}"
    assert written[differing[0]].startswith("VALUE=")
    assert read_setup(target).get("ARB_FRONT") == 7


def test_a_setup_that_was_never_read_is_written_in_the_games_own_form(tmp_path) -> None:
    """A new file has no shape to keep, so it takes the game's."""
    from acautotune.ac.setups import SetupValues

    path = write_setup(
        tmp_path / "new.ini",
        SetupValues(values={"ARB_FRONT": 4.0}, metadata={"CAR": ["MODEL=bmw_z4_gt3"]}),
    )

    assert path.read_text(encoding="utf-8") == (
        "[ARB_FRONT]\nVALUE=4\n\n[CAR]\nMODEL=bmw_z4_gt3\n\n"
    )


def test_a_click_index_parameter_stores_an_index(z4, saved) -> None:
    changed = set_physical(z4, saved, "ARB_FRONT", 55000)
    assert changed.get("ARB_FRONT") == 4
    assert physical_value(z4, changed, "ARB_FRONT") == pytest.approx(55000)


def test_a_physical_parameter_stores_the_value(z4, saved) -> None:
    changed = set_physical(z4, saved, "PRESSURE_LF", 23)
    assert changed.get("PRESSURE_LF") == 23
    assert physical_value(z4, changed, "PRESSURE_LF") == pytest.approx(23)


def test_a_value_outside_the_declared_range_is_refused(z4, saved) -> None:
    with pytest.raises(SetupError, match="outside the range"):
        set_physical(z4, saved, "PRESSURE_LF", 400)
    with pytest.raises(SetupError, match="outside the range"):
        set_physical(z4, saved, "ARB_FRONT", 10_000_000)


def test_one_click_moves_a_click_index_parameter_by_one_click(z4, saved) -> None:
    parameter = z4.parameter("ARB_FRONT")
    current = saved.get("ARB_FRONT")
    changed = nudge(z4, saved, "ARB_FRONT", 1)
    assert changed.get("ARB_FRONT") == current + 1
    assert physical_value(z4, changed, "ARB_FRONT") == pytest.approx(
        parameter.minimum + (current + 1) * parameter.step
    )


def test_one_click_moves_a_physical_parameter_by_one_step(z4, saved) -> None:
    parameter = z4.parameter("PRESSURE_LF")
    current = saved.get("PRESSURE_LF")
    # The driver changes the setup between sessions — that is what the tool is
    # for — so the saved value may be sitting at a legal edge, where one more
    # click would leave the range and be refused. The step that stays legal is
    # the one that must move by exactly one step.
    direction = 1
    if not parameter.physical_is_legal(current + parameter.step):
        direction = -1
    changed = nudge(z4, saved, "PRESSURE_LF", direction)
    assert changed.get("PRESSURE_LF") == pytest.approx(current + direction * parameter.step)


def test_a_parameter_the_car_does_not_declare_cannot_be_changed(z4, saved) -> None:
    """The compound selector is stored in the setup but not declared in setup.ini.

    Its range lives in the tyres file, not the setup file, so the tool knows
    the value exists and refuses to change it rather than guessing. Which
    compound the file holds is the game's business: the game rewrites the
    file when the driver picks another one.
    """
    assert saved.get("TYRES") is not None
    with pytest.raises(SetupError, match="does not declare"):
        set_physical(z4, saved, "TYRES", 1)


def test_diff_reports_physical_changes(z4, saved) -> None:
    parameter = z4.parameter("PRESSURE_LF")
    current = saved.get("PRESSURE_LF")
    clicks = 2 if parameter.physical_is_legal(current + 2 * parameter.step) else -2
    changed = nudge(z4, saved, "PRESSURE_LF", clicks)
    changes = diff(z4, saved, changed)
    assert changes == {"PRESSURE_LF": pytest.approx(clicks * parameter.step)}


def test_finds_the_setups_saved_for_a_car_and_track() -> None:
    found = list_setups(DOCS_ROOT / "setups", "bmw_z4_gt3", "generic")
    assert any(path.name == "last.ini" for path in found)


def test_default_setup_synthesizes_legal_setup_when_no_setup_on_disk() -> None:
    from acautotune.ac.setups import default_setup

    abarth = read_car(AC_ROOT, "abarth500")
    setup = default_setup(abarth)
    assert setup.model == "abarth500"
    for key, val in setup.values.items():
        param = abarth.parameter(key)
        assert param.is_legal(val)
    assert setup.get("PRESSURE_LF") == pytest.approx(32.0)
    assert setup.get("PRESSURE_LR") == pytest.approx(30.0)
