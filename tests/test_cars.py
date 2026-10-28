"""Tests for the car model: parameters, ranges and value representation."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import CarDataError, read_car
from acautotune.ac.ini import find_section, read_ini

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
HAS_AC = (AC_ROOT / "content" / "cars").is_dir()

#: The two cars these tests name, and whether this machine has them. A test
#: that fails because a car was uninstalled is measuring the machine's content
#: and not the code, and the content changes while the project is worked on.
#:
#: The Cadillac is skipped when it is absent, because it is a second example
#: used to show a difference and its absence is not a defect. The Z4 GT3 is
#: deliberately not skipped on: it is this project's reference case, every
#: number in the plan and the progress log is about that car, and a suite that
#: stayed green without it would be quiet about the one thing it cannot do.
CADILLAC = AC_ROOT / "content" / "cars" / "cadillac_ct5v_blackwing_c"
Z4 = AC_ROOT / "content" / "cars" / "bmw_z4_gt3"
HAS_CADILLAC = CADILLAC.is_dir()
HAS_Z4 = Z4.is_dir()


def test_ini_keeps_repeated_sections_apart() -> None:
    """`[FRONT]` and `[FRONT_1]` are different compounds and must not merge."""
    text = "[FRONT]\nPRESSURE_IDEAL=30\n[FRONT_1]\nPRESSURE_IDEAL=22\n"
    sections = read_ini(text)
    assert len(sections) == 2
    assert find_section(sections, "FRONT").get_float("PRESSURE_IDEAL") == 30
    assert find_section(sections, "FRONT_1").get_float("PRESSURE_IDEAL") == 22


def test_ini_ignores_comment_blocks_and_trailing_space() -> None:
    text = "/////\n;AERO\n/////\n[PRESSURE_LF]\nSHOW_CLICKS=0   \t\n\n"
    sections = read_ini(text)
    assert len(sections) == 1
    assert sections[0].get_int("SHOW_CLICKS") == 0


def test_ini_strips_a_trailing_comment_from_a_value() -> None:
    """The game's files put comments on the end of values, not on their own line."""
    text = "[FRONT]\nPRESSURE_IDEAL=26\t\t\t;Ideal pressure for grip\n"
    sections = read_ini(text)
    assert sections[0].get_float("PRESSURE_IDEAL") == 26


def test_ini_looks_keys_up_without_regard_to_case() -> None:
    sections = read_ini("[X]\nMin=10\n")
    assert sections[0].get_float("MIN") == 10


def test_a_click_index_parameter_converts_to_a_physical_value() -> None:
    from acautotune.ac.cars import SetupParameter

    arb = SetupParameter(
        key="ARB_FRONT",
        name="ARB Front",
        tab="SUSPENSIONS",
        minimum=19000,
        maximum=154000,
        step=9000,
        show_clicks=2,
        help_key="",
    )
    assert arb.stores_click_index is True
    assert arb.to_physical(4) == pytest.approx(55000)
    assert arb.from_physical(55000) == 4
    assert arb.click_count == 16


def test_a_physical_parameter_stores_its_own_value() -> None:
    from acautotune.ac.cars import SetupParameter

    pressure = SetupParameter(
        key="PRESSURE_LF",
        name="Pressure LF",
        tab="TYRES",
        minimum=10,
        maximum=40,
        step=1,
        show_clicks=0,
        help_key="",
    )
    assert pressure.stores_click_index is False
    assert pressure.to_physical(23) == 23
    assert pressure.from_physical(23) == 23
    assert pressure.is_legal(23) is True
    assert pressure.is_legal(41) is False


@pytest.mark.slow
@pytest.mark.skipif(not HAS_AC, reason="Assetto Corsa is not installed")
def test_reads_the_z4_gt3_parameter_space() -> None:
    car = read_car(AC_ROOT, "bmw_z4_gt3")

    assert car.source == "archive"
    assert car.has("ARB_FRONT")
    assert car.has("WING_2")
    assert car.has("PRESSURE_LF")

    arb = car.parameter("ARB_FRONT")
    assert arb.stores_click_index is True
    assert (arb.minimum, arb.maximum, arb.step) == (19000, 154000, 9000)

    wing = car.parameter("WING_2")
    assert wing.stores_click_index is False
    assert wing.maximum == 14


@pytest.mark.slow
@pytest.mark.skipif(not HAS_AC, reason="Assetto Corsa is not installed")
def test_the_damper_bands_are_read_from_the_cars_own_file() -> None:
    """The band boundary is the car's, and the answer has to be able to name it."""
    car = read_car(AC_ROOT, "bmw_z4_gt3")

    # This car writes a threshold for both directions on both axles, and the
    # values are the ones in its own file rather than numbers this tool picked.
    assert [(zone.axle, zone.direction, zone.boundary_m_s) for zone in car.damper_zones] == [
        ("front", "bump", 0.060),
        ("front", "rebound", 0.120),
        ("rear", "bump", 0.060),
        ("rear", "rebound", 0.120),
    ]
    assert car.zone_for("front", "bump").key == "DAMP_FAST_BUMPTHRESHOLD"
    assert car.zone_for("rear", "rebound").section == "REAR"


@pytest.mark.slow
@pytest.mark.skipif(
    not HAS_CADILLAC, reason="the Cadillac is not installed on this machine"
)
def test_reads_ideal_pressures_from_the_tyres_file() -> None:
    car = read_car(AC_ROOT, "cadillac_ct5v_blackwing_c")
    assert car.compounds
    assert car.compounds[0].ideal_pressure_front == pytest.approx(30)
    assert car.compounds[0].ideal_pressure_rear == pytest.approx(32)


@pytest.mark.slow
@pytest.mark.skipif(not HAS_AC, reason="Assetto Corsa is not installed")
def test_every_car_with_physics_can_be_read() -> None:
    """The whole point of decoding the archive: no real car is unreachable.

    A car that cannot be read is a car the tool cannot tune, and the failure
    has to be visible rather than silent. Folders with no physics at all are
    stubs, and are reported as such rather than counted as failures.
    """
    from acautotune.ac.cars import list_cars_with_physics, read_car

    playable = list_cars_with_physics(AC_ROOT)
    assert len(playable) > 50

    failures: list[str] = []
    for car_id in playable:
        try:
            spec = read_car(AC_ROOT, car_id)
        except CarDataError as error:
            failures.append(f"{car_id}: {error}")
            continue
        if not spec.parameters:
            failures.append(f"{car_id}: no parameters declared")

    assert not failures, f"unreadable cars: {failures[:10]}"


@pytest.mark.slow
@pytest.mark.skipif(not HAS_AC, reason="Assetto Corsa is not installed")
def test_cars_without_physics_are_reported_as_stubs() -> None:
    """A stub is not a broken car, and saying so matters."""
    from acautotune.ac.cars import CarDataError, classify_cars, list_cars, read_car

    kinds = classify_cars(AC_ROOT)
    stubs = [car_id for car_id, kind in kinds.items() if kind == "stub"]
    assert stubs, "the installation should contain some DLC stubs"

    with pytest.raises(CarDataError, match="stub"):
        read_car(AC_ROOT, stubs[0])

    assert len(list_cars(AC_ROOT)) == len(kinds)


def test_a_car_declares_the_version_of_its_own_data(tmp_path: Path) -> None:
    """The version says which physics the car runs."""
    from acautotune.ac.cars import _version_from_car_files

    car_root = tmp_path / "content" / "cars" / "a_car"
    car_root.mkdir(parents=True)
    (car_root / "data").mkdir()
    (car_root / "data" / "car.ini").write_text(
        "[HEADER]\nVERSION=extended-2\nTOTALMASS=1400\n", encoding="utf-8"
    )

    assert _version_from_car_files(tmp_path, "a_car") == "extended-2"


def test_a_car_without_a_version_declares_none(tmp_path: Path) -> None:
    from acautotune.ac.cars import _version_from_car_files

    car_root = tmp_path / "content" / "cars" / "a_car"
    car_root.mkdir(parents=True)
    (car_root / "data").mkdir()
    (car_root / "data" / "car.ini").write_text("[HEADER]\nTOTALMASS=1400\n", encoding="utf-8")

    assert _version_from_car_files(tmp_path, "a_car") is None


@pytest.mark.slow
@pytest.mark.skipif(
    not (HAS_Z4 and HAS_CADILLAC),
    reason="two cars of different data versions are needed, and this machine has "
    "no Cadillac or no Z4 GT3",
)
def test_the_cars_of_the_machine_declare_the_version_they_run() -> None:
    """Only the cars whose data is in the patch's own format run its physics."""
    from acautotune.reference.settings import car_runs_patch_physics

    z4 = read_car(AC_ROOT, "bmw_z4_gt3")
    cadillac = read_car(AC_ROOT, "cadillac_ct5v_blackwing_c")

    assert z4.version == "1"
    assert car_runs_patch_physics(z4.version) is False
    assert cadillac.version == "extended-2"
    assert car_runs_patch_physics(cadillac.version) is True

