from pathlib import Path

import pytest
from tests.test_optimizer import _space

from acautotune.ac.cars import CarSpec, SetupParameter
from acautotune.ac.setups import SetupValues
from acautotune.optimization.bounds import (
    lipschitz_region_bounds,
    regionwise_lipschitz_bounds,
    tightest_region_bounds,
)
from acautotune.optimization.search import Measurement, SearchSpace, certify


def _measured(space, pressure, spring, mean, radius=0.05):
    return Measurement(
        space.point({"PRESSURE_LF": pressure, "SPRING_RATE_LF": spring}),
        mean,
        radius,
        8,
        0.99,
    )


def _wide_space() -> SearchSpace:
    """A 4-by-4 grid, big enough for interior runs: an axis only splits into
    runs when some of its values were never measured."""

    def parameter(key: str) -> SetupParameter:
        return SetupParameter(
            key=key,
            name=key,
            tab="test",
            minimum=0.0,
            maximum=3.0,
            step=1.0,
            show_clicks=0,
            help_key="",
        )

    spec = CarSpec(
        car_id="wide_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": parameter("PRESSURE_LF"),
            "SPRING_RATE_LF": parameter("SPRING_RATE_LF"),
        },
        compounds=(),
        source="test",
    )
    return SearchSpace.from_car(
        spec,
        SetupValues(values={"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0}),
    )


def _five_points(space):
    """A car whose lap time is linear in both parameters (true slopes 0.3
    and 0.5 s per unit), with three values of each parameter measured."""
    return (
        _measured(space, 1.0, 1.0, 70.8),
        _measured(space, 0.0, 1.0, 70.5),
        _measured(space, 2.0, 1.0, 71.1),
        _measured(space, 1.0, 0.0, 70.3),
        _measured(space, 1.0, 2.0, 71.3),
    )


def _epsilon(space, measurements, regions):
    """The smallest epsilon this evidence and these bounds can certify."""
    incumbent = min(measurements, key=lambda measurement: measurement.mean_lap_s)
    remaining = min(
        [
            measurement.lower_s
            for measurement in measurements
            if measurement.point != incumbent.point
        ]
        + [region.lower_bound_s for region in regions],
        default=None,
    )
    assert remaining is not None
    certificate = certify(
        space,
        measurements,
        regions,
        epsilon_s=max(0.0, incumbent.upper_s - remaining),
        confidence=0.95,
    )
    assert certificate.certified
    return incumbent.upper_s - remaining


def test_the_boxes_cover_every_unmeasured_setup_exactly():
    space = _space()
    regions = regionwise_lipschitz_bounds(
        space,
        _five_points(space),
        {"PRESSURE_LF": 0.4, "SPRING_RATE_LF": 0.6},
    )

    assert regions
    assert sum(region.candidate_count for region in regions) == (
        space.candidate_count - 5
    )
    assert all(region.validated for region in regions)
    assert all(region.name.startswith("box-") for region in regions)


def test_regionwise_bounds_are_never_looser_than_the_single_region():
    space = _space()
    measurements = _five_points(space)
    sensitivities = {"PRESSURE_LF": 0.4, "SPRING_RATE_LF": 0.6}

    global_epsilon = _epsilon(
        space, measurements, lipschitz_region_bounds(space, measurements, sensitivities)
    )
    regionwise_epsilon = _epsilon(
        space,
        measurements,
        regionwise_lipschitz_bounds(space, measurements, sensitivities),
    )

    assert regionwise_epsilon <= global_epsilon + 1e-9


def test_regionwise_bounds_tighten_where_the_global_one_is_blind():
    """The wide grid leaves interior runs unmeasured around the (1, 1)
    measurement. The single-region envelope prices every anchor at the
    reach of the grid's endpoints, two steps away; the box around (1, 1)
    is priced at a one-step reach, so its bound is strictly stronger. The
    binding promise in a certificate is the weakest region's, so this is
    where region-wise bounds earn their keep — not everywhere, but exactly
    where the measurements leave gaps the global reach overstates."""
    space = _wide_space()
    measurements = (
        _measured(space, 0.0, 0.0, 70.0, radius=0.0),
        _measured(space, 1.0, 1.0, 70.5, radius=0.0),
        _measured(space, 0.0, 3.0, 71.2, radius=0.0),
        _measured(space, 3.0, 3.0, 71.8, radius=0.0),
    )
    sensitivities = {"PRESSURE_LF": 0.35, "SPRING_RATE_LF": 0.55}

    regionwise = regionwise_lipschitz_bounds(space, measurements, sensitivities)
    single = lipschitz_region_bounds(space, measurements, sensitivities)
    assert sum(region.candidate_count for region in regionwise) == 12
    weakest_region = min(region.lower_bound_s for region in regionwise)
    assert weakest_region > single[0].lower_bound_s


def test_a_full_grid_measured_leaves_nothing_to_bound():
    space = _space()
    measured = [
        _measured(space, float(p), float(s), 70.0)
        for p in space.axis("PRESSURE_LF").stored_values
        for s in space.axis("SPRING_RATE_LF").stored_values
    ]
    assert regionwise_lipschitz_bounds(
        space, measured, {"PRESSURE_LF": 0.1, "SPRING_RATE_LF": 0.1}
    ) == ()


def test_a_box_count_past_the_cap_falls_back_to_the_single_region():
    space = _space()
    measurements = (
        _measured(space, 1.0, 1.0, 70.8),
        _measured(space, 2.0, 1.0, 71.1),
    )
    regions = regionwise_lipschitz_bounds(
        space,
        measurements,
        {"PRESSURE_LF": 0.4, "SPRING_RATE_LF": 0.6},
        max_regions=1,
    )

    assert len(regions) == 1
    assert regions[0].name == "all-unmeasured"
    assert regions[0].candidate_count == space.candidate_count - 2


def test_regionwise_bounds_refuse_a_partial_envelope():
    space = _space()
    with pytest.raises(Exception, match="every car parameter"):
        regionwise_lipschitz_bounds(
            space,
            _five_points(space),
            {"PRESSURE_LF": 0.4},
        )


def test_a_cell_partition_refines_where_the_run_partition_collapses():
    """Coverage-spreading measures every axis value early, so the run
    partition becomes a single box. Fixed cells keep small boxes to price,
    and the bound is strictly stronger there."""
    space = _wide_space()
    measurements = (
        _measured(space, 0.0, 0.0, 70.0, radius=0.0),
        _measured(space, 3.0, 0.0, 70.9, radius=0.0),
        _measured(space, 0.0, 3.0, 71.0, radius=0.0),
        _measured(space, 3.0, 3.0, 71.9, radius=0.0),
        _measured(space, 1.0, 1.0, 70.4, radius=0.0),
        _measured(space, 2.0, 2.0, 70.8, radius=0.0),
    )
    sensitivities = {"PRESSURE_LF": 0.3, "SPRING_RATE_LF": 0.5}

    runs = regionwise_lipschitz_bounds(space, measurements, sensitivities)
    cells = regionwise_lipschitz_bounds(space, measurements, sensitivities, cells=2)

    # Every value of every axis is measured, so the run partition has one box.
    assert len(runs) == 1
    assert sum(region.candidate_count for region in cells) == (
        space.candidate_count - len(measurements)
    )
    assert len(cells) > len(runs)
    assert min(region.lower_bound_s for region in cells) > min(
        region.lower_bound_s for region in runs
    )


def test_the_tightest_partition_is_the_one_with_the_strongest_weakest_region():
    space = _wide_space()
    measurements = (
        _measured(space, 0.0, 0.0, 70.0, radius=0.0),
        _measured(space, 3.0, 3.0, 71.9, radius=0.0),
        _measured(space, 1.0, 1.0, 70.4, radius=0.0),
    )
    sensitivities = {"PRESSURE_LF": 0.3, "SPRING_RATE_LF": 0.5}

    chosen = tightest_region_bounds(space, measurements, sensitivities)
    candidates = [
        regionwise_lipschitz_bounds(space, measurements, sensitivities),
        regionwise_lipschitz_bounds(space, measurements, sensitivities, cells=2),
        regionwise_lipschitz_bounds(space, measurements, sensitivities, cells=3),
    ]
    best = max(min(region.lower_bound_s for region in found) for found in candidates)
    assert min(region.lower_bound_s for region in chosen) == pytest.approx(best)
    assert sum(region.candidate_count for region in chosen) == (
        space.candidate_count - len(measurements)
    )
