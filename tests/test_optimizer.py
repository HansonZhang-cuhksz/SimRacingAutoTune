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
