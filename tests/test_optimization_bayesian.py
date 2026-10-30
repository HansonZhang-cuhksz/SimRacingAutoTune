from tests.test_optimizer import _space

from acautotune.optimization.bayesian import GaussianResidualPredictor
from acautotune.optimization.optimizer import Prediction, StructuredOptimizer
from acautotune.optimization.search import Measurement


def test_gaussian_predictor_learns_residuals_after_two_stints():
    space = _space()
    predictor = GaussianResidualPredictor(
        space,
        lambda _point: Prediction(0.0, 0.5),
    )
    endpoint = space.point({"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 2.0})
    predictor.observe(Measurement(space.baseline, 70.0, 0.05, 8, 0.99))
    predictor.observe(Measurement(endpoint, 69.0, 0.05, 8, 0.99))

    prediction = predictor(endpoint)

    assert prediction.mean_lap_s < 70.0
    assert prediction.radius_s >= 0.5


def test_gaussian_predictor_uses_the_prior_until_it_has_two_stints():
    space = _space()
    predictor = GaussianResidualPredictor(
        space,
        lambda _point: Prediction(3.0, 0.4),
    )
    predictor.observe(Measurement(space.baseline, 70.0, 0.05, 8, 0.99))

    prediction = predictor(space.baseline)

    assert prediction.mean_lap_s == 3.0
    assert prediction.radius_s == 0.4


def test_staged_optimizer_feeds_new_measurements_to_an_adaptive_predictor():
    space = _space()
    predictor = GaussianResidualPredictor(
        space,
        lambda _point: Prediction(0.0, 1.0),
    )

    def evaluate(point):
        return Measurement(point, 70.0 + sum(point.values), 0.05, 8, 0.99)

    run = StructuredOptimizer(
        space,
        predictor,
        evaluate,
        max_evaluations=3,
    ).run()

    assert set(predictor._measurements) == {measurement.point for measurement in run.measurements}
