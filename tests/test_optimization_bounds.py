import json
from pathlib import Path

import pytest
from tests.test_optimizer import _space

from acautotune.ac.cars import CarSpec, SetupParameter
from acautotune.ac.setups import SetupValues
from acautotune.optimization.bounds import (
    lipschitz_region_bounds,
    load_validated_sensitivity_envelope,
)
from acautotune.optimization.search import Measurement, SearchSpace, SearchSpaceError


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


def test_lipschitz_bounds_keep_the_strongest_measured_lower_bound():
    space = _space()
    endpoint = space.point({"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 2.0})
    regions = lipschitz_region_bounds(
        space,
        (
            Measurement(space.baseline, 70.0, 0.0, 8, 0.99),
            Measurement(endpoint, 70.5, 0.0, 8, 0.99),
        ),
        {"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0},
    )

    assert regions[0].lower_bound_s == pytest.approx(68.0)


def test_lipschitz_bounds_refuse_missing_sensitivity():
    with pytest.raises(SearchSpaceError, match="every car parameter"):
        lipschitz_region_bounds(
            _space(),
            (Measurement(_space().baseline, 70.0, 0.1, 8, 0.99),),
            {"PRESSURE_LF": 2.0},
        )


def test_lipschitz_bounds_refuse_non_numeric_sensitivity():
    space = _space()

    with pytest.raises(SearchSpaceError, match="string parameter names and numeric values"):
        lipschitz_region_bounds(
            space,
            (Measurement(space.baseline, 70.0, 0.1, 8, 0.99),),
            {"PRESSURE_LF": "unknown", "SPRING_RATE_LF": 2.0},
        )


def test_sensitivity_loader_checks_identity_and_numeric_values(tmp_path: Path):
    path = tmp_path / "envelope.json"
    path.write_text(
        json.dumps(
            {
                "validated": True,
                "car_id": "test_car",
                "track_id": "test_track",
                "driver": "project_reference_ai",
                "sensitivities": {"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 3.0},
            }
        ),
        encoding="utf-8",
    )

    sensitivities = load_validated_sensitivity_envelope(
        path,
        car_id="test_car",
        track_id="test_track",
        driver="project_reference_ai",
    )

    assert sensitivities == {"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 3.0}


def test_sensitivity_loader_refuses_a_different_track(tmp_path: Path):
    path = tmp_path / "envelope.json"
    path.write_text(
        json.dumps(
            {
                "validated": True,
                "car_id": "test_car",
                "track_id": "other_track",
                "driver": "project_reference_ai",
                "sensitivities": {"PRESSURE_LF": 2.0, "SPRING_RATE_LF": 3.0},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(SearchSpaceError, match="track_id='test_track'"):
        load_validated_sensitivity_envelope(
            path,
            car_id="test_car",
            track_id="test_track",
            driver="project_reference_ai",
        )


def test_lipschitz_bounds_use_physical_distance_for_click_indices():
    parameter = SetupParameter(
        key="ARB_FRONT",
        name="ARB_FRONT",
        tab="test",
        minimum=0.0,
        maximum=20.0,
        step=10.0,
        show_clicks=1,
        help_key="",
    )
    spec = CarSpec(
        car_id="click_car",
        root=Path("."),
        parameters={"ARB_FRONT": parameter},
        compounds=(),
        source="test",
    )
    space = SearchSpace.from_car(
        spec,
        SetupValues(values={"ARB_FRONT": 1.0}),
    )
    regions = lipschitz_region_bounds(
        space,
        (Measurement(space.baseline, 70.0, 0.0, 8, 0.99),),
        {"ARB_FRONT": 0.1},
    )

    assert regions[0].lower_bound_s == pytest.approx(69.0)
