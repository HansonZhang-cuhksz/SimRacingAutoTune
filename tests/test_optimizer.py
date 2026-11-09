from __future__ import annotations

from pathlib import Path

from acautotune.ac.cars import CarSpec, SetupParameter
from acautotune.ac.setups import SetupValues
from acautotune.optimization.optimizer import Prediction, StructuredOptimizer
from acautotune.optimization.search import Measurement, SearchSpace


def _spec() -> CarSpec:
    def parameter(key: str) -> SetupParameter:
        return SetupParameter(
            key=key,
            name=key,
            tab="test",
            minimum=0.0,
            maximum=2.0,
            step=1.0,
            show_clicks=0,
            help_key="",
        )

    return CarSpec(
        car_id="test_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": parameter("PRESSURE_LF"),
            "SPRING_RATE_LF": parameter("SPRING_RATE_LF"),
        },
        compounds=(),
        source="test",
    )


def _space() -> SearchSpace:
    return SearchSpace.from_car(
        _spec(),
        SetupValues(values={"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0}),
    )


def test_the_model_guides_a_staged_search_without_trying_the_full_grid() -> None:
    space = _space()

    def objective(point) -> float:
        pressure, spring = point.values
        return 70.0 + (pressure - 2.0) ** 2 + (spring - 0.0) ** 2

    def predict(point) -> Prediction:
        return Prediction(objective(point), 0.01)

    def evaluate(point) -> Measurement:
        return Measurement(point, objective(point), 0.01, laps=8, confidence=0.99)

    run = StructuredOptimizer(
        space,
        predict,
        evaluate,
        max_evaluations=6,
        max_non_improving_per_stage=2,
        confidence=0.95,
    ).run()

    assert run.evaluated_count < space.candidate_count
    assert run.incumbent.point.values == (2.0, 0.0)
    assert run.certificate.status == "best_measured"
    assert [proposal.stage for proposal in run.proposals] == [1, 1, 2, 2]
    assert run.physical_evaluation_count > run.evaluated_count


def test_the_evaluator_sees_only_one_parameter_change_at_a_time() -> None:
    space = _space()
    calls = []

    def evaluate(point) -> Measurement:
        if calls:
            space.single_change(calls[-1], point)
        calls.append(point)
        return Measurement(point, 70.0 + sum(point.values), 0.01, laps=8, confidence=0.99)

    run = StructuredOptimizer(
        space,
        lambda point: Prediction(70.0 + sum(point.values), 0.0),
        evaluate,
        max_evaluations=4,
    ).run()

    assert run.evaluated_count == 4
    assert run.physical_evaluation_count == len(calls)
    assert len(calls) == 5


def test_multi_pass_cyclic_optimization_resolves_cross_parameter_coupling() -> None:
    space = _space()

    # Coupling: at baseline spring (1.0), optimal pressure is 1.0 (70.0s).
    # But when spring is reduced to 0.0, optimal pressure shifts to 0.0 (65.0s).
    def objective(point) -> float:
        pressure, spring = point.values
        if spring == 1.0:
            return {0.0: 72.0, 1.0: 70.0, 2.0: 72.0}[pressure]
        elif spring == 0.0:
            return {0.0: 65.0, 1.0: 68.0, 2.0: 71.0}[pressure]
        else:
            return 80.0

    def evaluate(point) -> Measurement:
        return Measurement(point, objective(point), 0.01, laps=8, confidence=0.99)

    # Pass 1 alone stops at (1.0, 0.0) because stage 1 was evaluated before stage 2 moved.
    run_pass1 = StructuredOptimizer(
        space,
        lambda point: Prediction(objective(point), 0.01),
        evaluate,
        max_evaluations=12,
        max_passes=1,
    ).run()
    assert run_pass1.incumbent.point.values == (1.0, 0.0)
    assert run_pass1.incumbent.mean_lap_s == 68.0

    # Pass 2 re-evaluates Stage 1 from the new platform (1.0, 0.0) and reaches the true optimum (0.0, 0.0).
    run_pass2 = StructuredOptimizer(
        space,
        lambda point: Prediction(objective(point), 0.01),
        evaluate,
        max_evaluations=12,
        max_passes=2,
    ).run()
    assert run_pass2.incumbent.point.values == (0.0, 0.0)
    assert run_pass2.incumbent.mean_lap_s == 65.0


def test_judge_rejection_overrules_faster_lap_time() -> None:
    space = _space()

    def evaluate(point) -> Measurement:
        pressure, spring = point.values
        # (2.0, 1.0) is faster in lap time (68.0 vs 70.0), but triggers refusal
        lap_time = 68.0 if pressure == 2.0 else 70.0
        return Measurement(point, lap_time, 0.01, laps=8, confidence=0.99)

    def judge_worse(before, after):
        # Refuse changes where pressure is 2.0 due to dynamic violation
        if after.values[0] == 2.0:
            return "worse"
        return "unclear"

    run = StructuredOptimizer(
        space,
        lambda point: Prediction(68.0 if point.values[0] == 2.0 else 70.0, 0.01),
        evaluate,
        max_evaluations=6,
        judge=judge_worse,
    ).run()

    # The proposal (2.0, 1.0) was rejected by the judge despite being faster; chosen remains baseline
    assert run.chosen.point.values == (1.0, 1.0)


def test_optimizer_stops_early_and_keeps_incumbent() -> None:
    space = _space()
    calls = []

    def evaluate(point) -> Measurement:
        calls.append(point)
        # baseline (1.0, 1.0) is 70.0s, next point is 69.0s
        lap_time = 70.0 if point.values == (1.0, 1.0) else 69.0
        return Measurement(point, lap_time, 0.01, laps=8, confidence=0.99)

    # Stop after evaluating 2 points (baseline + 1 proposal)
    run = StructuredOptimizer(
        space,
        lambda point: Prediction(69.0, 0.01),
        evaluate,
        max_evaluations=10,
        should_stop=lambda: len(calls) >= 2,
    ).run()

    # Early stop succeeded: did not evaluate all 10
    assert len(run.measurements) == 2
    assert run.incumbent.mean_lap_s == 69.0


def test_optimize_run_stops_and_writes_result_setup(tmp_path: Path, monkeypatch) -> None:
    from acautotune.optimization.run import optimize
    from acautotune.ac.setups import read_setup

    space = _space()
    setup_file = tmp_path / "autotune-result.ini"
    evidence_file = tmp_path / "evidence.json"
    calls = []

    def objective(point):
        return 70.0 if point.values == (1.0, 1.0) else 68.5

    monkeypatch.setattr(
        "acautotune.optimization.session.measurement_from_session",
        lambda point, _session, confidence: Measurement(point, objective(point), 0.01, 8, confidence),
    )

    def apply(point):
        pass

    def drive(point):
        calls.append(point)
        return object()

    artifact = optimize(
        space,
        apply_setup=apply,
        drive_session=drive,
        predictor=lambda p: Prediction(69.0, 0.01),
        setup_path=setup_file,
        evidence_path=evidence_file,
        max_evaluations=10,
        should_stop=lambda: len(calls) >= 2,
    )

    assert setup_file.is_file()
    assert evidence_file.is_file()
    saved_setup = read_setup(setup_file)
    assert len(saved_setup.values) > 0

