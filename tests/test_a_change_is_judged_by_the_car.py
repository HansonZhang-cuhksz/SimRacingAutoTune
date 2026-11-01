"""A change is judged by what the car did, and the clock is the tie-break.

The rule that was followed predicts which measures move and which way. A
change whose predicted measure moved the wrong way is refused however fast
the lap was — a quicker lap with worse behaviour is the driver or the
conditions, not the setup. A change whose measures moved as predicted is
kept even when the stopwatch has not caught up yet. When the measures cannot
tell, the lap time decides, as it always did.
"""

from __future__ import annotations

from tests.test_optimizer import _space

from acautotune.optimization.optimizer import Prediction, StructuredOptimizer
from acautotune.optimization.search import Measurement


def _measure(point, lap: float) -> Measurement:
    return Measurement(point, lap, 0.01, 8, 0.99)


def _run(judge, *, faster_second: bool):
    space = _space()
    baseline = space.baseline
    pressure_down = space.point({"PRESSURE_LF": 0.0, "SPRING_RATE_LF": 1.0})
    # A prior that always proposes the same change first, so the run is
    # decided by the judge and not by the ranking.
    def predict(point) -> Prediction:
        return Prediction(70.0 if point == pressure_down else 71.0, 0.0)

    def evaluate(point) -> Measurement:
        if point == pressure_down:
            return _measure(point, 70.0 if faster_second else 71.0)
        return _measure(point, 71.0)

    run = StructuredOptimizer(
        space,
        predict,
        evaluate,
        max_evaluations=2,
        max_non_improving_per_stage=1,
        confidence=0.95,
        judge=judge,
    ).run()
    return run, baseline, pressure_down


def test_a_change_whose_behaviour_went_wrong_is_refused_despite_a_faster_lap():
    run, baseline, _ = _run(lambda before, after: "worse", faster_second=True)

    assert run.chosen.point == baseline
    assert run.chosen.mean_lap_s == 71.0


def test_a_change_whose_behaviour_moved_as_predicted_is_kept_despite_a_slower_lap():
    run, basline, pressure_down = _run(lambda before, after: "better", faster_second=False)

    assert run.chosen.point == pressure_down


def test_when_the_behaviour_cannot_tell_the_lap_time_decides():
    run, baseline, pressure_down = _run(lambda before, after: "unclear", faster_second=True)
    assert run.chosen.point == pressure_down

    run, baseline, _pressure_down = _run(lambda before, after: "unclear", faster_second=False)
    assert run.chosen.point == baseline


def test_with_no_judge_the_run_behaves_as_it_did_before():
    run, baseline, pressure_down = _run(None, faster_second=True)

    assert run.chosen.point == pressure_down
