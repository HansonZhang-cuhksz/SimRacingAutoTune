import pytest
from tests.test_optimizer import _space

from acautotune.optimization.bounds import lipschitz_region_bounds
from acautotune.optimization.optimizer import Prediction, StructuredOptimizer
from acautotune.optimization.search import Measurement


def test_dynamic_bound_provider_certifies_without_evaluating_the_grid():
    space = _space()

    def evaluate(point):
        return Measurement(point, 70.0, 0.1, 8, 0.99)

    def predict(_point):
        return Prediction(70.0, 0.1)

    def regions(measurements):
        return lipschitz_region_bounds(
            space,
            tuple(measurements),
            {"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 2.0},
            noise_radius_s=0.1,
        )

    run = StructuredOptimizer(
        space,
        predict,
        evaluate,
        max_evaluations=1,
        epsilon_s=10.0,
        confidence=0.95,
    ).run(regions)

    assert run.evaluated_count == 1
    assert run.evaluated_count < space.candidate_count
    assert run.certificate.certified


def test_a_run_with_no_epsilon_asked_for_certifies_its_tightest_claim():
    """The driver should not have to guess a tolerance. Asked for nothing,
    the certificate carries the smallest epsilon its evidence supports."""
    space = _space()

    def evaluate(point):
        return Measurement(point, 70.0, 0.1, 8, 0.99)

    def regions(measurements):
        return lipschitz_region_bounds(
            space,
            tuple(measurements),
            {"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 2.0},
            noise_radius_s=0.1,
        )

    run = StructuredOptimizer(
        space,
        lambda _point: Prediction(70.0, 0.1),
        evaluate,
        max_evaluations=1,
        epsilon_s=None,
        confidence=0.95,
    ).run(regions)

    assert run.certificate.certified
    bound = regions(run.measurements)[0].lower_bound_s
    assert run.certificate.epsilon_s == pytest.approx(
        max(0.0, run.incumbent.upper_s - bound)
    )
