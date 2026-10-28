"""Tests for the response atlas: the memory of what a change did."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from acautotune.diagnosis.atlas import (
    Atlas,
    AtlasError,
    Measure,
    Response,
    SweepRecord,
    Swept,
)


def _response(after: float = 1.0) -> Response:
    return Response(
        car_id="bmw_z4_gt3",
        track_id="magione",
        rule_id="understeer-overall",
        parameter="ARB_FRONT",
        before=4.0,
        after=after,
        measured_at="2026-10-25T18:57:50",
        measures=(Measure(name="front_roll_share", before=0.581, after=0.548),),
        lap_time_before_s=72.015,
        lap_time_after_s=72.656,
        pace_before=0.0929,
        pace_after=0.0622,
        verdict="confirmed",
    )


def test_a_missing_atlas_is_an_empty_one(tmp_path: Path) -> None:
    atlas = Atlas.load(tmp_path / "atlas.json")

    assert atlas.responses == ()


def test_a_response_survives_a_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    Atlas.load(path).record(_response())

    again = Atlas.load(path)

    assert len(again.responses) == 1
    stored = again.responses[0]
    assert stored.parameter == "ARB_FRONT"
    assert stored.measures[0].name == "front_roll_share"
    assert stored.lap_time_after_s == pytest.approx(72.656)
    assert stored.verdict == "confirmed"


def test_recording_appends_and_keeps_the_earlier_response(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(_response(after=1.0))
    atlas.record(_response(after=2.0))

    again = Atlas.load(path)

    assert [response.after for response in again.responses] == [1.0, 2.0]


def test_the_fastest_run_is_the_one_the_driver_is_left_with(tmp_path: Path) -> None:
    """The lap time is the objective of the search."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(_response(after=1.0))
    atlas.record(
        replace(_response(after=2.0), lap_time_after_s=72.9, parameter="ARB_REAR")
    )
    atlas.record(
        replace(_response(after=3.0), lap_time_after_s=71.4, parameter="PRESSURE_LF")
    )

    best = Atlas.load(path).best("bmw_z4_gt3", "magione")

    assert best is not None
    assert best.lap_time_after_s == pytest.approx(71.4)
    assert best.parameter == "PRESSURE_LF"


def test_a_run_that_was_not_timed_is_not_the_fastest_one(tmp_path: Path) -> None:
    """A round that was not timed says nothing about how fast the car was."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(
        Response(
            car_id="bmw_z4_gt3",
            track_id="magione",
            rule_id="understeer-overall",
            parameter="ARB_FRONT",
            before=4.0,
            after=1.0,
            measured_at="2026-10-25T18:57:50",
        )
    )

    assert Atlas.load(path).best("bmw_z4_gt3", "magione") is None


def test_the_fastest_run_of_another_car_is_not_this_car_s(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(_response(after=1.0))

    assert Atlas.load(path).best("cadillac_ct5v_blackwing_c", "magione") is None


def test_how_much_the_best_lap_moves_on_its_own_is_measured(tmp_path: Path) -> None:
    """The best laps of the rounds say how much the driving alone moves the
    number, and one round that was different does not widen it."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    for lap in (71.990, 71.980, 71.899, 72.656):
        atlas.record(replace(_response(after=1.0), lap_time_after_s=lap))

    scatter = Atlas.load(path).lap_time_scatter("bmw_z4_gt3", "magione")

    assert scatter is not None
    assert scatter < 0.1, "one round that was different must not widen the yardstick"


def test_too_few_rounds_give_no_yardstick(tmp_path: Path) -> None:
    """A yardstick that is guessed is worse than none."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(_response(after=1.0))
    atlas.record(replace(_response(after=2.0), lap_time_after_s=71.99))

    assert Atlas.load(path).lap_time_scatter("bmw_z4_gt3", "magione") is None


def test_the_shape_of_a_round_survives_a_round_trip(tmp_path: Path) -> None:
    """The median lap time and the lap count are what say how much the
    best lap rests on."""
    path = tmp_path / "atlas.json"
    Atlas.load(path).record(
        replace(
            _response(after=1.0),
            lap_time_median_after_s=73.087,
            laps_after=14,
            lap_time_median_before_s=72.928,
            laps_before=11,
        )
    )

    stored = Atlas.load(path).responses[0]

    assert stored.lap_time_median_after_s == pytest.approx(73.087)
    assert stored.laps_after == 14
    assert stored.lap_time_median_before_s == pytest.approx(72.928)
    assert stored.laps_before == 11



def test_the_store_finds_what_was_tried_before(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    Atlas.load(path).record(_response(after=1.0))

    atlas = Atlas.load(path)

    assert atlas.find("bmw_z4_gt3", "magione", "ARB_FRONT", 1.0) is not None
    assert atlas.find("bmw_z4_gt3", "magione", "ARB_FRONT", 3.0) is None
    assert atlas.find("other_car", "magione", "ARB_FRONT", 1.0) is None


def test_a_broken_atlas_is_an_error_rather_than_an_empty_history(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    path.write_text("not json at all", encoding="utf-8")

    with pytest.raises(AtlasError):
        Atlas.load(path)


def test_the_written_file_is_readable_json(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    Atlas.load(path).record(_response())

    document = json.loads(path.read_text(encoding="utf-8"))

    assert list(document) == ["responses", "sweeps", "baselines"]
    assert document["responses"][0]["parameter"] == "ARB_FRONT"
    assert document["sweeps"] == []
    assert document["baselines"] == []

# --- the sweeps, which are experiments and not responses -------------------


def _sweep(parameter: str = "PRESSURE_LF") -> SweepRecord:
    return SweepRecord(
        car_id="bmw_z4_gt3",
        track_id="magione",
        parameter=parameter,
        measured_at="2026-10-29T10:00:00",
        points=(
            Swept(value=24.0, best_lap_s=72.100, grip=1.180, laps=4),
            Swept(value=26.0, best_lap_s=71.600, grip=1.210, laps=4),
            Swept(value=28.0, best_lap_s=72.300, grip=1.170, laps=4),
        ),
        notes=("the car, the track and the driver were the same at every value",),
        compound="Slick Soft",
        air_temperature_c=22.0,
        track_temperature_c=31.0,
    )


def test_a_sweep_survives_a_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    Atlas.load(path).record_sweep(_sweep())

    again = Atlas.load(path)

    assert len(again.sweeps) == 1
    sweep = again.sweeps[0]
    assert sweep.parameter == "PRESSURE_LF"
    assert len(sweep.points) == 3
    assert sweep.points[1].value == pytest.approx(26.0)
    assert sweep.points[1].best_lap_s == pytest.approx(71.600)
    assert sweep.points[1].grip == pytest.approx(1.210)
    assert sweep.points[1].laps == 4
    assert sweep.compound == "Slick Soft"
    assert sweep.track_temperature_c == pytest.approx(31.0)


def test_the_fastest_value_of_a_sweep_is_its_best(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    Atlas.load(path).record_sweep(_sweep())

    best = Atlas.load(path).sweeps[0].best

    assert best is not None
    assert best.value == pytest.approx(26.0)


def test_a_sweep_of_one_adjustment_is_asked_for_by_name(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record_sweep(_sweep("PRESSURE_LF"))
    atlas.record_sweep(_sweep("ARB_FRONT"))

    found = Atlas.load(path).sweeps_of("bmw_z4_gt3", "magione", "pressure_lf")

    assert len(found) == 1
    assert found[0].parameter == "PRESSURE_LF"


def test_the_sweeps_are_newest_first(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    first = _sweep()
    second = SweepRecord(
        car_id=first.car_id,
        track_id=first.track_id,
        parameter=first.parameter,
        measured_at="2026-10-30T10:00:00",
        points=first.points,
    )
    atlas.record_sweep(first)
    atlas.record_sweep(second)

    found = Atlas.load(path).sweeps_of("bmw_z4_gt3", "magione", "PRESSURE_LF")

    assert [sweep.measured_at[:10] for sweep in found] == ["2026-10-30", "2026-10-29"]


def test_a_sweep_that_found_nothing_is_still_kept(tmp_path: Path) -> None:
    """A sweep whose difference was inside its own scatter is evidence: it
    says those values are not worth separating."""
    path = tmp_path / "atlas.json"
    Atlas.load(path).record_sweep(
        SweepRecord(
            car_id="bmw_z4_gt3",
            track_id="magione",
            parameter="PRESSURE_LF",
            measured_at="2026-10-29T10:00:00",
            points=(Swept(value=24.0, laps=0), Swept(value=26.0, laps=0)),
            notes=("no value produced a lap the car finished",),
        )
    )

    kept = Atlas.load(path).sweeps[0]

    assert kept.best is None
    assert kept.notes


def test_an_atlas_written_before_sweeps_existed_still_loads(tmp_path: Path) -> None:
    """A file with no sweep list is not a fault: it is an older atlas."""
    path = tmp_path / "atlas.json"
    path.write_text(json.dumps({"responses": []}), encoding="utf-8")

    atlas = Atlas.load(path)

    assert atlas.responses == ()
    assert atlas.sweeps == ()


def test_a_sweep_list_that_is_not_a_list_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "atlas.json"
    path.write_text(json.dumps({"responses": [], "sweeps": "no"}), encoding="utf-8")

    with pytest.raises(AtlasError):
        Atlas.load(path)


def test_recording_a_sweep_keeps_the_responses(tmp_path: Path) -> None:
    """The two kinds of record live in one file and neither replaces the other."""
    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record(_response())
    atlas.record_sweep(_sweep())

    again = Atlas.load(path)

    assert len(again.responses) == 1
    assert len(again.sweeps) == 1

# --- what the prescription quotes from a sweep -----------------------------


def test_the_prescription_quotes_the_fastest_value_of_a_sweep(tmp_path: Path) -> None:
    """A sweep is the strongest thing the tool knows about an adjustment,
    because it held everything else still."""
    from acautotune.cli import _swept_note

    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record_sweep(_sweep())

    note = _swept_note(atlas, "bmw_z4_gt3", "magione", "PRESSURE_LF")

    assert note is not None
    assert "3 values" in note
    assert "26" in note
    assert "71.600" in note
    assert "1.210" in note


def test_nothing_is_quoted_for_an_adjustment_that_was_never_swept(
    tmp_path: Path,
) -> None:
    from acautotune.cli import _swept_note

    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record_sweep(_sweep())

    assert _swept_note(atlas, "bmw_z4_gt3", "magione", "ARB_FRONT") is None
    assert _swept_note(atlas, "bmw_z4_gt3", "monza", "PRESSURE_LF") is None


def test_a_sweep_that_produced_one_lap_says_only_that(tmp_path: Path) -> None:
    """One value that produced a lap is not a comparison, and the note says
    what it has rather than calling it a fastest."""
    from acautotune.cli import _swept_note

    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record_sweep(
        SweepRecord(
            car_id="bmw_z4_gt3",
            track_id="magione",
            parameter="PRESSURE_LF",
            measured_at="2026-10-29T10:00:00",
            points=(Swept(value=26.0, best_lap_s=71.600, laps=4), Swept(value=28.0, laps=0)),
        )
    )

    note = _swept_note(atlas, "bmw_z4_gt3", "magione", "PRESSURE_LF")

    assert note is not None
    assert "26" in note
    assert "only value" in note
