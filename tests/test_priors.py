"""Tests for the per-car priors: what one step of a change did on this car."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car
from acautotune.diagnosis.atlas import Atlas, Measure, Response
from acautotune.diagnosis.priors import for_parameter, priors

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
HAS_AC = (AC_ROOT / "content" / "cars").is_dir()


def _response(
    parameter: str = "ARB_FRONT",
    before: float = 4.0,
    after: float = 1.0,
    measure: str = "understeer_ratio",
    value_before: float = 1.210,
    value_after: float = 1.175,
    lap_before: float | None = 72.015,
    lap_after: float | None = 72.656,
) -> Response:
    return Response(
        car_id="bmw_z4_gt3",
        track_id="magione",
        rule_id="understeer-overall",
        parameter=parameter,
        before=before,
        after=after,
        measured_at="2026-10-26T19:13:40",
        measures=(Measure(name=measure, before=value_before, after=value_after),),
        lap_time_before_s=lap_before,
        lap_time_after_s=lap_after,
        verdict="partly confirmed",
    )


@pytest.fixture(scope="module")
def z4():
    if not HAS_AC:
        pytest.skip("Assetto Corsa is not installed")
    return read_car(AC_ROOT, "bmw_z4_gt3")


def _atlas(tmp_path: Path, responses: list[Response]) -> Atlas:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    for response in responses:
        atlas.record(response)
    return Atlas.load(path)


def test_a_click_index_adjustment_is_counted_in_clicks(tmp_path: Path, z4) -> None:
    """The car stores the click index itself, so the clicks are the difference."""
    atlas = _atlas(tmp_path, [_response()])

    found = priors(atlas, z4, "bmw_z4_gt3", "magione")

    assert len(found) == 1
    assert found[0].steps == pytest.approx(3.0)


def test_a_physical_adjustment_is_counted_in_the_cars_own_steps(tmp_path: Path, z4) -> None:
    """The spring rate is moved in steps of ten, as the car declares."""
    atlas = _atlas(
        tmp_path,
        [_response(parameter="SPRING_RATE_LF", before=170.0, after=160.0)],
    )

    found = priors(atlas, z4, "bmw_z4_gt3", "magione")

    assert found[0].steps == pytest.approx(1.0)


def test_the_effect_is_given_per_step(tmp_path: Path, z4) -> None:
    atlas = _atlas(tmp_path, [_response()])

    found = priors(atlas, z4, "bmw_z4_gt3", "magione")

    # The ratio fell by 0.035 over three clicks.
    assert found[0].effect == pytest.approx(-0.035)
    assert found[0].per_step == pytest.approx(-0.035 / 3.0)


def test_the_lap_time_is_given_per_step_too(tmp_path: Path, z4) -> None:
    atlas = _atlas(tmp_path, [_response()])

    found = priors(atlas, z4, "bmw_z4_gt3", "magione")

    assert found[0].lap_time_effect_s == pytest.approx(0.641 / 3.0)


def test_another_car_is_not_this_car_s(tmp_path: Path, z4) -> None:
    other = Response(
        **{
            **_response().__dict__,
            "car_id": "cadillac_ct5v_blackwing_c",
        }
    )
    atlas = _atlas(tmp_path, [other])

    assert priors(atlas, z4, "bmw_z4_gt3", "magione") == ()


def test_the_priors_of_one_adjustment_can_be_asked_for(tmp_path: Path, z4) -> None:
    atlas = _atlas(
        tmp_path,
        [_response(), _response(parameter="SPRING_RATE_LF", before=170.0, after=160.0)],
    )

    found = for_parameter(atlas, z4, "bmw_z4_gt3", "magione", "ARB_FRONT")

    assert len(found) == 1
    assert found[0].parameter == "ARB_FRONT"


def test_a_change_with_no_lap_time_has_no_lap_time_effect(tmp_path: Path, z4) -> None:
    atlas = _atlas(tmp_path, [_response(lap_before=None, lap_after=None)])

    found = priors(atlas, z4, "bmw_z4_gt3", "magione")

    assert found[0].lap_time_effect_s is None
