"""Tests for the baseline: the car as it was before the search touched it.

The first round of a loop changes nothing, and what it measures is the car as it
started. Every later round is compared with it, so it is kept. A search that
does not keep it can say which of its own rounds was fastest and not whether it
beat where it began, and a run of one round would measure the car and keep
nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.diagnosis.atlas import Atlas, Baseline, Measure, Response


def _baseline(lap: float | None = 72.0) -> Baseline:
    return Baseline(
        car_id="bmw_z4_gt3",
        track_id="magione",
        measured_at="2026-10-28T10:00:00",
        lap_time_s=lap,
        lap_time_median_s=72.4 if lap is not None else None,
        pace_variation=0.06,
        laps=8,
        grip=1.1968,
        setup={"ARB_FRONT": 4.0},
        log="ac-20261028-100000.csv",
    )


def _response(lap: float, parameter: str = "ARB_FRONT") -> Response:
    return Response(
        car_id="bmw_z4_gt3",
        track_id="magione",
        rule_id="understeer-overall",
        parameter=parameter,
        before=4.0,
        after=3.0,
        measured_at="2026-10-28T11:00:00",
        measures=(Measure(name="understeer_ratio", before=1.21, after=1.19),),
        lap_time_before_s=72.0,
        lap_time_after_s=lap,
        verdict="confirmed",
        setup={"ARB_FRONT": 3.0},
    )


def test_a_baseline_survives_a_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    Atlas.load(path).record_baseline(_baseline())

    again = Atlas.load(path)

    assert len(again.baselines) == 1
    item = again.baselines[0]
    assert item.lap_time_s == pytest.approx(72.0)
    assert item.laps == 8
    assert item.grip == pytest.approx(1.1968)
    assert item.setup == {"ARB_FRONT": 4.0}
    assert item.log == "ac-20261028-100000.csv"


def test_an_atlas_without_baselines_still_loads(tmp_path: Path) -> None:
    """An atlas written before baselines existed is not a fault."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(_response(71.5))

    again = Atlas.load(path)

    assert len(again.responses) == 1
    assert again.baselines == ()


def test_a_baseline_counts_as_a_round_for_the_yardstick(tmp_path: Path) -> None:
    """A baseline is the car measured and left alone, which is the clearest
    example of the driving moving the lap time."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record_baseline(_baseline(72.00))
    atlas.record(_response(71.90))
    atlas.record(_response(72.10, "SPRING_RATE_LF"))

    assert atlas.lap_time_scatter("bmw_z4_gt3", "magione") is not None


def test_one_baseline_alone_is_not_a_yardstick(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record_baseline(_baseline())

    assert atlas.lap_time_scatter("bmw_z4_gt3", "magione") is None


def test_the_fastest_run_may_be_the_baseline(tmp_path: Path) -> None:
    """A search that never beat the car it started from has to be able to say
    so, and the answer is to leave the car alone."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record_baseline(_baseline(72.00))
    atlas.record(_response(72.40))

    fastest = atlas.fastest("bmw_z4_gt3", "magione")

    assert fastest is not None
    lap, what, _when = fastest
    assert lap == pytest.approx(72.00)
    assert "as it started" in what


def test_the_fastest_run_may_be_a_change(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record_baseline(_baseline(72.00))
    atlas.record(_response(71.50))

    fastest = atlas.fastest("bmw_z4_gt3", "magione")

    assert fastest is not None
    lap, what, _when = fastest
    assert lap == pytest.approx(71.50)
    assert "ARB_FRONT 4 -> 3" in what


def test_no_run_at_all_is_none(tmp_path: Path) -> None:
    atlas = Atlas.load(tmp_path / "atlas.json")

    assert atlas.fastest("bmw_z4_gt3", "magione") is None


def test_a_baseline_with_no_lap_is_not_a_candidate(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record_baseline(_baseline(None))
    atlas.record(_response(72.40))

    fastest = atlas.fastest("bmw_z4_gt3", "magione")

    assert fastest is not None
    assert fastest[0] == pytest.approx(72.40)


def test_another_track_does_not_answer_for_this_one(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record_baseline(_baseline(72.00))

    assert atlas.fastest("bmw_z4_gt3", "monza") is None
