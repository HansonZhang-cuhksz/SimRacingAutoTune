"""A parameter the car writes in a finer unit becomes searchable.

Four cambers on the Z4 GT3 are tenths of a degree against a declaration in
whole degrees, so the whole search space used to be refused. With the factor
derived from the car's own files (`ADR-0064`), the declaration is read in the
file's unit and the adjustment is searched like any other — and a parameter
whose unit cannot be reconciled is still refused.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.test_optimizer import _spec

from acautotune.ac.cars import CarSpec, SetupParameter
from acautotune.ac.setups import SetupValues
from acautotune.optimization.search import SearchSpace, SearchSpaceError


def _camber_spec() -> CarSpec:
    return CarSpec(
        car_id="camber_car",
        root=Path("."),
        parameters={
            "CAMBER_LF": SetupParameter(
                key="CAMBER_LF",
                name="CAMBER_LF",
                tab="ALIGNMENT",
                minimum=-5.0,
                maximum=-0.5,
                step=1.0,
                show_clicks=0,
                help_key="",
            )
        },
        compounds=(),
        source="test",
    )


def test_a_camber_stored_in_tenths_is_adopted_with_its_scale():
    space = SearchSpace.from_car(_camber_spec(), SetupValues(values={"CAMBER_LF": -27.0}))

    axis = space.axis("CAMBER_LF")
    assert axis.scale == pytest.approx(0.1)
    # The declaration now speaks the file's unit: -5..-0.5 degrees are -50..-5
    # tenths, stepped by one tenth because that is the finest change the file
    # expresses. -27 is on that grid; it is not on the degree grid.
    assert axis.parameter.minimum == pytest.approx(-50.0)
    assert axis.parameter.maximum == pytest.approx(-5.0)
    assert axis.parameter.step == pytest.approx(1.0)
    assert -27.0 in axis.stored_values
    assert -30.0 in axis.stored_values


def test_a_parameter_with_no_reconciling_factor_is_still_refused():
    damper = SetupParameter(
        key="DAMP_FAST_REBOUND_LF",
        name="DAMP_FAST_REBOUND_LF",
        tab="DAMPERS",
        minimum=4484.0,
        maximum=6200.0,
        step=143.0,
        show_clicks=1,
        help_key="",
    )
    spec = CarSpec(
        car_id="damper_car",
        root=Path("."),
        parameters={"DAMP_FAST_REBOUND_LF": damper},
        compounds=(),
        source="test",
    )

    with pytest.raises(SearchSpaceError, match="no whole power of ten"):
        SearchSpace.from_car(
            spec, SetupValues(values={"DAMP_FAST_REBOUND_LF": 38.0})
        )


def test_a_parameter_already_in_its_declared_unit_keeps_scale_one():
    space = SearchSpace.from_car(_spec(), SetupValues(values={"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0}))

    assert all(axis.scale == 1.0 for axis in space.axes)
