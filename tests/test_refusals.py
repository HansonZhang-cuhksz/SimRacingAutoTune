"""Tests for what the tool refuses to offer, and why.

The refusals are the tool's memory: what this car has already been told
here, and what came of it. The lap time is the objective, so a direction
that made the car slower is refused even when the mechanism held.
"""

from __future__ import annotations

from pathlib import Path

from acautotune.diagnosis.atlas import Atlas, Response
from acautotune.diagnosis.playbook import refuses_tried


def _response(
    parameter: str = "ARB_FRONT",
    before: float = 4.0,
    after: float = 1.0,
    verdict: str = "partly confirmed",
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
        lap_time_before_s=lap_before,
        lap_time_after_s=lap_after,
        verdict=verdict,
    )


def _atlas(tmp_path: Path, responses: list[Response]) -> Atlas:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    for response in responses:
        atlas.record(response)
    return Atlas.load(path)


def test_a_value_the_car_has_already_had_is_refused(tmp_path: Path) -> None:
    atlas = _atlas(tmp_path, [_response(after=1.0)])

    reason = refuses_tried(atlas, "bmw_z4_gt3", "magione")("ARB_FRONT", 3.0, 1.0)

    assert reason is not None
    assert "already been at 1" in reason


def test_a_direction_that_made_the_car_slower_is_refused(tmp_path: Path) -> None:
    """The mechanism held and the car was slower, so the direction is out."""
    atlas = _atlas(tmp_path, [_response(after=1.0, lap_after=72.656)])

    reason = refuses_tried(atlas, "bmw_z4_gt3", "magione")("ARB_FRONT", 3.0, 2.0)

    assert reason is not None
    assert "0.641 s slower" in reason


def test_a_direction_that_made_the_car_faster_is_not_refused(tmp_path: Path) -> None:
    atlas = _atlas(tmp_path, [_response(after=1.0, lap_after=71.5)])

    reason = refuses_tried(atlas, "bmw_z4_gt3", "magione")("ARB_FRONT", 3.0, 2.0)

    assert reason is None


def test_a_difference_inside_the_scatter_is_not_a_reason(tmp_path: Path) -> None:
    """A difference the driving alone could have produced is not a result."""
    atlas = _atlas(
        tmp_path,
        [
            _response(after=1.0, lap_before=72.0, lap_after=72.001),
            _response(after=2.0, lap_before=72.0, lap_after=72.005),
            _response(after=3.0, lap_before=72.0, lap_after=72.010),
        ],
    )

    reason = refuses_tried(atlas, "bmw_z4_gt3", "magione")("ARB_FRONT", 4.0, 0.0)

    assert reason is None


def test_the_other_direction_is_not_refused(tmp_path: Path) -> None:
    """Softening the front bar cost time; stiffening it has not been tried."""
    atlas = _atlas(tmp_path, [_response(after=1.0, lap_after=72.656)])

    reason = refuses_tried(atlas, "bmw_z4_gt3", "magione")("ARB_FRONT", 2.0, 3.0)

    assert reason is None


def test_a_change_that_moved_nothing_is_refused(tmp_path: Path) -> None:
    atlas = _atlas(tmp_path, [_response(verdict="falsified", lap_after=72.0)])

    reason = refuses_tried(atlas, "bmw_z4_gt3", "magione")("ARB_FRONT", 3.0, 2.0)

    assert reason is not None
    assert "falsified" in reason


def test_a_change_of_another_car_does_not_refuse_this_one(tmp_path: Path) -> None:
    response = _response(after=1.0, lap_after=72.656)
    other = Response(
        **{
            **response.__dict__,
            "car_id": "cadillac_ct5v_blackwing_c",
        }
    )
    atlas = _atlas(tmp_path, [other])

    reason = refuses_tried(atlas, "bmw_z4_gt3", "magione")("ARB_FRONT", 3.0, 2.0)

    assert reason is None
