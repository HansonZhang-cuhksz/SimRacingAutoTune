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
