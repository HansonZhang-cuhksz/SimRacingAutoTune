"""A sweep's finding is acted on, not only quoted.

A sweep is the strongest thing the tool knows about an adjustment, because it
held the car, the track and the reference driver still. If the tool only quoted
it and then made a one-step guess from the rule, the first live experiment
would produce knowledge the tool did not use.

So where a sweep found a value clear of its own scatter, the change goes to
that value. Where the difference was inside the sweep's own scatter, the sweep
has found nothing and the rule stands.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car
from acautotune.ac.setups import last_setup_path, read_setup
from acautotune.diagnosis.atlas import Atlas, SweepRecord, Swept
from acautotune.diagnosis.prescribe import resolve
from acautotune.diagnosis.rules import Candidate
from acautotune.paths import discover

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


@pytest.fixture(scope="module")
def spec():
    return read_car(discover().install_root, "bmw_z4_gt3")


@pytest.fixture(scope="module")
def setup():
    """The car's setup, with the pressure put back in the middle of its range.

    These tests are about what a prescription does with a rule and a sweep,
    not about where the driver has left the car. A live run can leave a
    pressure at the end of its range — measured on this machine, the front
    left sat at 48 psi after an aborted search — and at the end of the range
    the rule's own change is correctly refused, which would fail a test that
    is asking a different question.
    """
    saved = read_setup(last_setup_path(discover().setups_root, "bmw_z4_gt3"))
    middle = saved.with_values({"PRESSURE_LF": 24.0, "PRESSURE_RF": 24.0})
    return middle


def _sweep(values_and_times: tuple[tuple[float, float], ...], parameter="PRESSURE_LF"):
    """A recorded sweep, with the laps that say how much it repeats.

    The laps matter: whether the fastest value was faster by more than the
    driving is worth is a question about them, so a record without laps cannot
    be judged a result at all.
    """
    return SweepRecord(
        car_id="bmw_z4_gt3",
        track_id="magione",
        parameter=parameter,
        measured_at="2026-10-29T12:00:00",
        points=tuple(
            Swept(
                value=value,
                best_lap_s=best,
                laps=4,
                steady_laps=tuple(best + offset for offset in (0.0, 0.05, 0.02, 0.09)),
            )
            for value, best in values_and_times
        ),
    )


def _candidate(parameter="PRESSURE_LF") -> Candidate:
    return Candidate(
        parameter=parameter,
        change="more",
        amount=1.0,
        amount_unit="psi",
        expected="more pressure",
        counter_effect="less grip",
    )


def test_a_sweep_that_found_something_is_what_the_tool_proposes(
    spec, setup, tmp_path: Path
) -> None:
    """The measurement beats the rule of thumb."""
    atlas = Atlas.load(tmp_path / "atlas.json")
    # 28 psi is 0.400 s clear of the next value, and the sweep scatters by
    # about 0.067 s, so that is a result.
    atlas.record_sweep(
        _sweep(((27.0, 71.900), (28.0, 71.500), (29.0, 71.850)))
    )

    measured = atlas.swept_values("bmw_z4_gt3", "magione")
    # Both corners of the axle, because the sweep drove both at that value.
    assert measured == {"PRESSURE_LF": 28.0, "PRESSURE_RF": 28.0}

    resolution = resolve(spec, setup, _candidate(), measured)

    assert resolution.made
    assert resolution.change.after_stored == pytest.approx(28.0)


def test_a_sweep_that_found_nothing_leaves_the_rule_alone(
    spec, setup, tmp_path: Path
) -> None:
    """A sweep whose differences are inside its own scatter is not a result."""
    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record_sweep(
        _sweep(((27.0, 71.900), (28.0, 71.880), (29.0, 71.870)))
    )

    measured = atlas.swept_values("bmw_z4_gt3", "magione")
    assert measured == {}

    resolution = resolve(spec, setup, _candidate(), measured)

    assert resolution.made
    # the rule's own one step, not the sweep's value
    assert resolution.change.after_stored != pytest.approx(28.0)


def test_a_recorded_sweep_keeps_the_laps_it_was_judged_on(
    tmp_path: Path,
) -> None:
    """A sweep read back from the atlas is judged by the laps it measured.

    The yardstick is the laps, so a record that dropped them could not be
    judged at all -- and the sweep that wrote it would then be the only thing
    that ever knew whether its best value was clear of the driving.
    """
    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record_sweep(_sweep(((27.0, 71.900), (28.0, 71.500), (29.0, 71.850))))

    again = Atlas.load(tmp_path / "atlas.json")
    recorded = again.sweeps_of("bmw_z4_gt3", "magione", "PRESSURE_LF")

    assert len(recorded) == 1
    assert len(recorded[0].points[0].steady_laps) == 4
    assert recorded[0].is_a_result() is True


def test_a_sweep_of_another_car_is_not_used(
    spec, setup, tmp_path: Path
) -> None:
    atlas = Atlas.load(tmp_path / "atlas.json")
    record = _sweep(((27.0, 71.900), (28.0, 71.500), (29.0, 71.850)))
    atlas.record_sweep(
        SweepRecord(
            car_id="bmw_m3_e30",
            track_id=record.track_id,
            parameter=record.parameter,
            measured_at=record.measured_at,
            points=record.points,
        )
    )

    assert atlas.swept_values("bmw_z4_gt3", "magione") == {}


def test_a_car_already_at_the_swept_value_is_not_changed_again(
    spec, setup, tmp_path: Path
) -> None:
    """Saying "already at the value the sweep found" is an answer, not a change."""
    current = setup.get("PRESSURE_LF")
    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record_sweep(
        _sweep(
            (
                (current - 1.0, 71.900),
                (current, 71.500),
                (current + 1.0, 71.850),
            )
        )
    )

    resolution = resolve(
        spec, setup, _candidate(), atlas.swept_values("bmw_z4_gt3", "magione")
    )

    assert not resolution.made
    assert "sweep found fastest" in resolution.reason


def test_the_sweep_also_sets_the_other_corner_of_the_axle(
    spec, setup, tmp_path: Path
) -> None:
    """A sweep drove both corners at the same value, so the change does too."""
    atlas = Atlas.load(tmp_path / "atlas.json")
    atlas.record_sweep(
        _sweep(((27.0, 71.900), (28.0, 71.500), (29.0, 71.850)))
    )

    resolution = resolve(
        spec, setup, _candidate(), atlas.swept_values("bmw_z4_gt3", "magione")
    )

    assert resolution.made
    assert resolution.change.sibling is not None
    key, _before, after = resolution.change.sibling
    assert key == "PRESSURE_RF"
    assert after == pytest.approx(28.0)
