from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import CarSpec, SetupParameter
from acautotune.ac.setups import SetupValues
from acautotune.optimization.search import (
    Measurement,
    RegionBound,
    SearchSpace,
    SearchSpaceError,
    SetupPoint,
    certify,
)


def _parameter(
    key: str,
    minimum: float,
    maximum: float,
    step: float,
    show_clicks: int = 0,
) -> SetupParameter:
    return SetupParameter(
        key=key,
        name=key,
        tab="test",
        minimum=minimum,
        maximum=maximum,
        step=step,
        show_clicks=show_clicks,
        help_key="",
    )


def _spec() -> CarSpec:
    return CarSpec(
        car_id="test_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": _parameter("PRESSURE_LF", 20.0, 22.0, 1.0),
            "SPRING_RATE_LF": _parameter("SPRING_RATE_LF", 1.0, 3.0, 1.0),
            "WING_1": _parameter("WING_1", 0.0, 2.0, 1.0),
            "ARB_FRONT": _parameter("ARB_FRONT", 10.0, 30.0, 10.0, show_clicks=2),
        },
        compounds=(),
        source="test",
    )


def _setup() -> SetupValues:
    return SetupValues(
        values={
            "PRESSURE_LF": 21.0,
            "SPRING_RATE_LF": 2.0,
            "WING_1": 1.0,
            "ARB_FRONT": 1.0,
        }
    )


def test_the_search_space_comes_from_the_car_and_keeps_stored_values() -> None:
    space = SearchSpace.from_car(_spec(), _setup())

    assert space.keys == ("PRESSURE_LF", "SPRING_RATE_LF", "WING_1", "ARB_FRONT")
    assert space.candidate_count == 3 * 3 * 3 * 3
    assert space.axis("ARB_FRONT").stored_values == (0.0, 1.0, 2.0)
    assert space.axis("ARB_FRONT").physical_values == (10.0, 20.0, 30.0)
    assert space.baseline.values == (21.0, 2.0, 1.0, 1.0)


def test_neighbors_are_limited_to_the_requested_tuning_stage() -> None:
    space = SearchSpace.from_car(_spec(), _setup())

    neighbors = space.neighbors(space.baseline, stage=1)

    assert len(neighbors) == 2
    assert all(point.values[1:] == space.baseline.values[1:] for point in neighbors)


def test_a_multi_parameter_candidate_is_reached_one_change_at_a_time() -> None:
    space = SearchSpace.from_car(_spec(), _setup())
    target = space.point(
        {
            "PRESSURE_LF": 20.0,
            "SPRING_RATE_LF": 2.0,
            "WING_1": 2.0,
            "ARB_FRONT": 1.0,
        }
    )

    transitions = space.transitions_to(target)

    assert [transition.change.parameter for transition in transitions] == [
        "PRESSURE_LF",
        "WING_1",
    ]
    assert all(
        sum(
            before != after
            for before, after in zip(
                transition.before.values, transition.after.values, strict=True
            )
        )
        == 1
        for transition in transitions
    )


def test_two_changes_in_one_experiment_are_refused() -> None:
    space = SearchSpace.from_car(_spec(), _setup())
    target = space.point(
        {
            "PRESSURE_LF": 20.0,
            "SPRING_RATE_LF": 1.0,
            "WING_1": 1.0,
            "ARB_FRONT": 1.0,
        }
    )

    with pytest.raises(SearchSpaceError, match="exactly one"):
        space.single_change(space.baseline, target)


def test_a_finite_grid_is_required_for_a_continuous_parameter() -> None:
    spec = CarSpec(
        car_id="continuous_car",
        root=Path("."),
        parameters={"DAMP_BUMP_LF": _parameter("DAMP_BUMP_LF", 0.0, 1.0, 0.0)},
        compounds=(),
        source="test",
    )
    setup = SetupValues(values={"DAMP_BUMP_LF": 0.5})

    with pytest.raises(SearchSpaceError, match="positive declared step"):
        SearchSpace.from_car(spec, setup)

    space = SearchSpace.from_car(
        spec,
        setup,
        values={"DAMP_BUMP_LF": (0.25, 0.5, 0.75)},
    )
    assert space.candidate_count == 3


def _measurement(point: SetupPoint, mean: float, radius: float = 0.01) -> Measurement:
    return Measurement(point, mean, radius, laps=8, confidence=0.95)


def test_without_validated_bounds_the_result_is_only_best_measured() -> None:
    space = SearchSpace.from_car(_spec(), _setup())
    result = certify(
        space,
        [_measurement(space.baseline, 70.0)],
        [],
        epsilon_s=0.02,
        confidence=0.95,
    )

    assert result.status == "best_measured"
    assert not result.certified
    assert "no validated lower bound" in result.reason


def test_a_validated_bound_can_certify_an_epsilon_optimal_setup() -> None:
    space = SearchSpace.from_car(_spec(), _setup())
    competitor = space.neighbors(space.baseline, stage=1)[0]
    result = certify(
        space,
        [_measurement(space.baseline, 70.0), _measurement(competitor, 70.05)],
        [
            RegionBound(
                name="all remaining stages",
                lower_bound_s=70.04,
                candidate_count=space.candidate_count - 2,
                validated=True,
            )
        ],
        epsilon_s=0.02,
        confidence=0.95,
        assumptions=("the physics surrogate lower bound is admissible",),
    )

    assert result.status == "certified_epsilon_optimal"
    assert result.certified
    assert result.unexplored_count == space.candidate_count - 2
    assert result.remaining_lower_bound_s == pytest.approx(70.04)
    assert result.assumptions == ("the physics surrogate lower bound is admissible",)


def test_a_bound_that_leaves_room_for_a_faster_setup_refuses_certification() -> None:
    space = SearchSpace.from_car(_spec(), _setup())
    result = certify(
        space,
        [_measurement(space.baseline, 70.0)],
        [
            RegionBound(
                name="unexplored",
                lower_bound_s=69.8,
                candidate_count=space.candidate_count - 1,
                validated=True,
            )
        ],
        epsilon_s=0.02,
        confidence=0.95,
    )

    assert result.status == "best_measured"
    assert "could still be faster" in result.reason


def test_bounds_that_do_not_cover_every_untested_setup_refuse_certification() -> None:
    space = SearchSpace.from_car(_spec(), _setup())
    result = certify(
        space,
        [_measurement(space.baseline, 70.0)],
        [
            RegionBound(
                name="one region only",
                lower_bound_s=70.2,
                candidate_count=1,
                validated=True,
            )
        ],
        epsilon_s=0.02,
        confidence=0.95,
    )

    assert result.status == "best_measured"
    assert "do not cover every untested setup" in result.reason


def test_search_space_disallows_tyre_compound() -> None:
    spec = CarSpec(
        car_id="test_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": _parameter("PRESSURE_LF", 20.0, 22.0, 1.0),
            "TYRES": _parameter("TYRES", 0.0, 2.0, 1.0, show_clicks=1),
        },
        compounds=(),
        source="test",
    )
    setup = SetupValues(values={"PRESSURE_LF": 21.0, "TYRES": 0.0})

    # When requested explicitly, it raises SearchSpaceError with explanation
    with pytest.raises(SearchSpaceError, match="auto tuning cannot change the tyre compound"):
        SearchSpace.from_car(spec, setup, keys=["TYRES"])

    # When whole-car search space is built, TYRES is excluded from axes
    space = SearchSpace.from_car(spec, setup)
    assert "TYRES" not in [axis.key for axis in space.axes]
    assert [axis.key for axis in space.axes] == ["PRESSURE_LF"]


def test_search_space_disallows_driver_aids_abs_and_tc() -> None:
    spec = CarSpec(
        car_id="test_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": _parameter("PRESSURE_LF", 20.0, 22.0, 1.0),
            "ABS": _parameter("ABS", 0.0, 1.0, 1.0, show_clicks=1),
            "TRACTION_CONTROL": _parameter("TRACTION_CONTROL", 0.0, 2.0, 1.0, show_clicks=1),
        },
        compounds=(),
        source="test",
    )
    setup = SetupValues(values={"PRESSURE_LF": 21.0, "ABS": 1.0, "TRACTION_CONTROL": 1.0})

    with pytest.raises(SearchSpaceError, match="auto tuning cannot change driver aids"):
        SearchSpace.from_car(spec, setup, keys=["ABS"])

    with pytest.raises(SearchSpaceError, match="auto tuning cannot change driver aids"):
        SearchSpace.from_car(spec, setup, keys=["TRACTION_CONTROL"])

    space = SearchSpace.from_car(spec, setup)
    assert "ABS" not in [axis.key for axis in space.axes]
    assert "TRACTION_CONTROL" not in [axis.key for axis in space.axes]
    assert [axis.key for axis in space.axes] == ["PRESSURE_LF"]


def test_search_space_disallows_fuel() -> None:
    spec = CarSpec(
        car_id="test_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": _parameter("PRESSURE_LF", 20.0, 22.0, 1.0),
            "FUEL": _parameter("FUEL", 10.0, 80.0, 5.0),
        },
        compounds=(),
        source="test",
    )
    setup = SetupValues(values={"PRESSURE_LF": 21.0, "FUEL": 40.0})

    with pytest.raises(SearchSpaceError, match="auto tuning cannot change fuel level"):
        SearchSpace.from_car(spec, setup, keys=["FUEL"])

    space = SearchSpace.from_car(spec, setup)
    assert "FUEL" not in [axis.key for axis in space.axes]
    assert [axis.key for axis in space.axes] == ["PRESSURE_LF"]


def test_search_space_unbinds_left_and_right_tyres() -> None:
    spec = CarSpec(
        car_id="test_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": _parameter("PRESSURE_LF", 20.0, 22.0, 1.0),
            "PRESSURE_RF": _parameter("PRESSURE_RF", 20.0, 22.0, 1.0),
            "PRESSURE_LR": _parameter("PRESSURE_LR", 20.0, 22.0, 1.0),
            "PRESSURE_RR": _parameter("PRESSURE_RR", 20.0, 22.0, 1.0),
            "SPRING_RATE_LF": _parameter("SPRING_RATE_LF", 100.0, 200.0, 10.0),
            "SPRING_RATE_RF": _parameter("SPRING_RATE_RF", 100.0, 200.0, 10.0),
        },
        compounds=(),
        source="test",
    )
    setup = SetupValues(
        values={
            "PRESSURE_LF": 21.0,
            "PRESSURE_RF": 21.0,
            "PRESSURE_LR": 21.0,
            "PRESSURE_RR": 21.0,
            "SPRING_RATE_LF": 150.0,
            "SPRING_RATE_RF": 150.0,
        }
    )

    space = SearchSpace.from_car(spec, setup)
    # Tyre pressures stay per-corner (uncoupled)
    assert "PRESSURE_LF" in space.keys
    assert "PRESSURE_RF" in space.keys
    assert "PRESSURE_LR" in space.keys
    assert "PRESSURE_RR" in space.keys
    assert space.axis("PRESSURE_LF").members == ()
    assert space.axis("PRESSURE_RF").members == ()

    # Springs remain coupled on axle
    assert "SPRING_RATE_FRONT" in space.keys
    assert space.axis("SPRING_RATE_FRONT").members == ("SPRING_RATE_LF", "SPRING_RATE_RF")



