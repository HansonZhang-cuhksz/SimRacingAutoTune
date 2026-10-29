"""What the tool does with the model's own record, and what it refuses to write.

Two rules, both learned from damage on this machine.

The first: a price is quoted from the time layer, so the prescription has to say
how the model has done here. A price from a model that has been wrong every
time is not the same statement as one from a model that has held.

The second: the atlas is the record of one car at one track, and every number
the tool reads afterwards comes out of it. A measurement of a log that does not
say whose car it was is a guess at the bottom of all of that, and it is not
written down.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.diagnosis.atlas import Atlas, Response
from acautotune.telemetry import car_of_log
from acautotune.telemetry.ingest import TelemetryLog


def _log(**meta: str) -> TelemetryLog:
    return TelemetryLog(
        path=Path("session.csv"),
        columns=["time_s"],
        rows=[[0.0]],
        meta=dict(meta),
    )


def _response(**overrides) -> Response:
    values = {
        "car_id": "bmw_z4_gt3",
        "track_id": "magione",
        "rule_id": "understeer-overall",
        "parameter": "WING_2",
        "before": 5.0,
        "after": 6.0,
        "measured_at": "2026-10-29T12:00:00",
        "lap_time_before_s": 71.532,
        "lap_time_after_s": 71.500,
        "predicted_s": -0.033,
        "prediction_verdict": "held",
    }
    values.update(overrides)
    return Response(**values)


def test_the_record_counts_what_held_and_what_failed(tmp_path: Path) -> None:
    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record(_response(prediction_verdict="held"))
    atlas.record(_response(prediction_verdict="failed"))
    atlas.record(_response(prediction_verdict="failed"))
    atlas.record(_response(prediction_verdict="unscored"))

    record = atlas.prediction_record("bmw_z4_gt3", "magione")

    assert record.held == 1
    assert record.failed == 2
    assert record.unscored == 1
    assert record.scored == 3
    assert "1 held and 2 failed of 3 scored" in record.description


def test_the_record_says_when_nothing_has_been_scored(tmp_path: Path) -> None:
    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record(_response(prediction_verdict=""))

    record = atlas.prediction_record("bmw_z4_gt3", "magione")

    assert record.scored == 0
    assert "no prediction" in record.description


def test_the_record_says_when_a_prediction_could_not_be_judged(
    tmp_path: Path,
) -> None:
    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record(_response(prediction_verdict="unscored"))

    record = atlas.prediction_record("bmw_z4_gt3", "magione")

    assert record.scored == 0
    assert "have not been scored yet" in record.description


def test_the_record_keeps_how_far_each_prediction_was_out(tmp_path: Path) -> None:
    """The error is signed the way the prediction was: a model that said a gain
    of a tenth and measured two tenths has an error of a tenth."""
    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record(
        _response(
            lap_time_before_s=72.000,
            lap_time_after_s=71.800,
            predicted_s=-0.100,
            prediction_verdict="failed",
        )
    )

    record = atlas.prediction_record("bmw_z4_gt3", "magione")

    assert record.errors == pytest.approx((-0.100 - (-0.200),))


def test_a_log_that_names_the_car_may_be_recorded() -> None:
    assert car_of_log.may_be_recorded(_log(car_name="BMW Z4 GT3")) is None


def test_a_log_that_says_nothing_is_not_recorded() -> None:
    """It is measured and reported; it is not written into the record.

    Three records of another car got into this machine's atlas exactly this
    way, and one of them had the distance between two tracks written down as a
    change of 56 seconds.
    """
    reason = car_of_log.may_be_recorded(_log())

    assert reason is not None
    assert "not written into the car's atlas" in reason
