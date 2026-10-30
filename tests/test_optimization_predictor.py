from tests.test_optimizer import _space

from acautotune.optimization.predictor import PhysicsPrior


class _Pricer:
    def worth(self, parameter, before_stored, after_stored):
        if parameter == "PRESSURE_LF":
            return -0.2 * (after_stored - before_stored)
        return None


def test_physics_prior_ranks_modelled_moves_and_keeps_unknowns_uncertain():
    space = _space()
    prior = PhysicsPrior(space, _Pricer(), unknown_radius_s=2.0, known_radius_s=0.1)

    pressure = space.neighbors(space.baseline, stage=1)[0]
    spring = space.neighbors(space.baseline, stage=2)[0]

    pressure_prediction = prior(pressure)
    spring_prediction = prior(spring)

    assert pressure_prediction.mean_lap_s == 0.2
    assert pressure_prediction.radius_s == 0.1
    assert spring_prediction.mean_lap_s == 0.0
    assert spring_prediction.radius_s == 2.0


def test_physics_prior_without_a_model_stays_explicitly_uncertain():
    prior = PhysicsPrior(_space(), unknown_radius_s=2.0)

    prediction = prior(prior.space.baseline)

    assert prediction.mean_lap_s == 0.0
    assert prediction.radius_s == 2.0
