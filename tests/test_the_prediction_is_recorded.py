"""The model's own prediction, scored in the loop and kept with the record.

The time layer says what a change is worth before the round is spent on it. A
prediction nobody scores is advice that cannot be wrong, and the atlas exists
to judge advice across the rounds that tested it -- so the score of the
prediction belongs beside the response, not only in a command a person runs by
hand.

These are about the record: a response carries what was predicted and what came
of it, it survives being written to the atlas and read back, and an atlas
written before the field existed still loads.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.diagnosis.atlas import Atlas, Response


def _response(**overrides) -> Response:
    values = {
        "car_id": "bmw_z4_gt3",
        "track_id": "magione",
        "rule_id": "understeer-overall",
        "parameter": "WING_2",
        "before": 5.0,
        "after": 6.0,
        "measured_at": "2026-10-29T11:00:00",
        "lap_time_before_s": 71.532,
        "lap_time_after_s": 71.500,
    }
    values.update(overrides)
    return Response(**values)


def test_the_prediction_and_its_verdict_are_written_down(tmp_path: Path) -> None:
    """A prediction that is kept is a prediction that can be judged later."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(_response(predicted_s=-0.033, prediction_verdict="held"))

    again = Atlas.load(path)
    kept = again.responses[0]

    assert kept.predicted_s == pytest.approx(-0.033)
    assert kept.prediction_verdict == "held"


def test_an_atlas_from_before_the_field_still_loads(tmp_path: Path) -> None:
    """An absence is not a fault: a response written before the scoring
    existed carries no prediction, and asking for one must not fail."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(_response())

    again = Atlas.load(path)
    kept = again.responses[0]

    assert kept.predicted_s is None
    assert kept.prediction_verdict == ""


def test_the_score_of_a_prediction_is_the_one_the_verifier_reports() -> None:
    """The loop and the verify command score the same prediction the same way.

    The score is how far the prediction was from what the car did, judged
    against how much the lap time moves here on its own. A car that gained
    more than the model said is not a pass by being better than predicted:
    the model was wrong by that much either way.
    """
    from acautotune.optimization.score import score

    # the model said 0.033 s, and the car gained about that
    judged = score(-0.033, -0.050, 0.067)
    assert judged.verdict == "held"

    # the model said 0.033 s, and the car gained four times that
    judged = score(-0.033, -0.120, 0.067)
    assert judged.verdict == "failed"

    # the model said a gain, and the car lost time
    judged = score(-0.033, 0.150, 0.067)
    assert judged.verdict == "failed"

    # no prediction at all
    judged = score(None, -0.120, 0.067)
    assert judged.verdict == "unscored"
