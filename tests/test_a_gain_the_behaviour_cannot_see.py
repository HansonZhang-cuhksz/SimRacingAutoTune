"""A direction the pace says helped is not refused.

The refusal that stops the search used to read only the car's behaviour, and
the behaviour cannot see a change this small: it scatters by about 0.03 lap to
lap while a click of toe moves it by about 0.014. So a change that worked comes
out "unclear", and a refusal that reads only that stops the search on its first
good change.

Measured on this machine on 29 October: the search said

    nothing more to change on this car:
      TOE_OUT_LF: TOE_OUT_LF was moved from 4 to 3 on 2026-10-29 and unclear;
      it will not be moved again in that direction

while the pace of the same two rounds said the car was 0.049 s a lap quicker.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.diagnosis.atlas import Atlas, Response
from acautotune.diagnosis.playbook import refuses_tried


def _atlas(tmp_path: Path, *responses: Response) -> Atlas:
    """An atlas holding these responses and nothing else."""
    atlas = Atlas.load(tmp_path / "bmw_z4_gt3__magione.json")
    for response in responses:
        atlas.record(response)
    return atlas


def _response(**overrides) -> Response:
    fields = {
        "car_id": "bmw_z4_gt3",
        "track_id": "magione",
        "rule_id": "understeer-entry",
        "parameter": "TOE_OUT_LF",
        "before": 4.0,
        "after": 3.0,
        "measured_at": "2026-10-29T16:14:55",
        "verdict": "unclear",
    }
    fields.update(overrides)
    return Response(**fields)


def test_a_direction_the_pace_says_helped_is_offered_again(tmp_path: Path) -> None:
    """The behaviour was unclear and the pace said 0.049 s a lap quicker."""
    atlas = _atlas(
        tmp_path,
        _response(pace_limit_s=0.0473, pace_difference_s=-0.0494),
    )
    refuse = refuses_tried(atlas, "bmw_z4_gt3", "magione")

    assert refuse("TOE_OUT_LF", 3.0, 2.0) is None, (
        "the change was a gain the pace could see; refusing it stops the search "
        "on its first good change"
    )


def test_a_direction_the_pace_says_nothing_about_is_refused(
    tmp_path: Path,
) -> None:
    """Unclear on the behaviour and no pace either: it was tried, and it said
    nothing."""
    atlas = _atlas(tmp_path, _response(verdict="unclear"))
    refuse = refuses_tried(atlas, "bmw_z4_gt3", "magione")

    assert refuse("TOE_OUT_LF", 3.0, 2.0) is not None


def test_a_direction_the_pace_says_cost_time_is_refused(tmp_path: Path) -> None:
    """The pace is the measure that can see it, in both directions."""
    atlas = _atlas(
        tmp_path,
        _response(verdict="confirmed", pace_limit_s=0.04, pace_difference_s=+0.09),
    )
    refuse = refuses_tried(atlas, "bmw_z4_gt3", "magione")

    assert refuse("TOE_OUT_LF", 3.0, 2.0) is not None


def test_a_falsified_prediction_is_still_refused(tmp_path: Path) -> None:
    """A measure that moved the wrong way is not a gain, whatever the pace."""
    atlas = _atlas(tmp_path, _response(verdict="falsified"))
    refuse = refuses_tried(atlas, "bmw_z4_gt3", "magione")

    assert refuse("TOE_OUT_LF", 3.0, 2.0) is not None


def test_a_record_without_a_pace_does_not_block_one_with_a_gain(
    tmp_path: Path,
) -> None:
    """The same change is recorded more than once, and the early ones have no
    pace in them.

    A manual check and a round of the loop both write the same change, and the
    records made before the pace was kept have nothing in that field. Reading
    only the first record found one with no pace and refused a direction the
    same atlas also held a measured gain for -- measured: the search stopped
    after round two, citing `TOE_OUT_LF was moved from 4 to 3 and unclear`,
    while the atlas held a record of that change worth 0.027 s a lap.
    """
    atlas = _atlas(
        tmp_path,
        _response(measured_at="2026-10-29T16:14:55", verdict="unclear"),
        _response(measured_at="2026-10-29T19:20:00", verdict="unclear"),
        _response(
            measured_at="2026-10-29T19:34:00",
            verdict="unclear",
            pace_limit_s=0.02125,
            pace_difference_s=-0.0272,
        ),
    )
    refuse = refuses_tried(atlas, "bmw_z4_gt3", "magione")

    assert refuse("TOE_OUT_LF", 3.0, 2.0) is None, (
        "one of the records says the car was quicker; the direction is worth "
        "going further in"
    )


def test_the_pace_is_kept_in_the_file(tmp_path: Path) -> None:
    """A number that is only in memory is a number the next run does not have.

    The yardstick and the pace difference were being held on the response and
    never written, so a search that stopped and started again read an atlas
    with nothing in those fields.
    """
    path = tmp_path / "bmw_z4_gt3__magione.json"
    atlas = Atlas.load(path)
    atlas.record(_response(pace_limit_s=0.0473, pace_difference_s=-0.0494))

    reloaded = Atlas.load(path).responses[0]

    assert reloaded.pace_limit_s == pytest.approx(0.0473)
    assert reloaded.pace_difference_s == pytest.approx(-0.0494)
