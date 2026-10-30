import pytest
from tests.test_optimizer import _space

from acautotune.optimization.bounds import lipschitz_region_bounds
from acautotune.optimization.search import Measurement, SearchSpaceError


def test_lipschitz_bounds_cover_unmeasured_points():
    space = _space()
    measurements = (Measurement(space.baseline, 70.0, 0.1, 8, 0.99),)
    regions = lipschitz_region_bounds(
        space,
        measurements,
        {"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 2.0},
        noise_radius_s=0.1,
    )
    assert len(regions) == 1
    assert regions[0].candidate_count == space.candidate_count - 1
    assert all(region.validated for region in regions)


def test_lipschitz_bounds_refuse_missing_sensitivity():
    with pytest.raises(SearchSpaceError, match="every car parameter"):
        lipschitz_region_bounds(
            _space(),
            (Measurement(_space().baseline, 70.0, 0.1, 8, 0.99),),
            {"PRESSURE_LF": 2.0},
        )
