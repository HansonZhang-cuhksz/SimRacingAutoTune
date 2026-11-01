"""The axle premise: one setting per axle, where the premise holds.

The two pressures on a front axle are one setting, as are the springs and
the dampers — the sweep already moves both corners at once for that reason.
The search now does the same: where the fitted corners agree, the axle is
one axis, and a run explores front and rear rather than a car with one soft
corner and one stiff, which is an asymmetry the premise rules out, not a
setup worth a stint.
"""

from __future__ import annotations

from pathlib import Path

from acautotune.ac.cars import CarSpec, SetupParameter
from acautotune.ac.setups import SetupValues
from acautotune.optimization.search import SearchSpace


def _corner(key: str, family: str, minimum: float = 15.0, maximum: float = 30.0) -> SetupParameter:
    return SetupParameter(
        key=key,
        name=key,
        tab="test",
        minimum=minimum,
        maximum=maximum,
        step=1.0,
        show_clicks=0,
        help_key="",
    )


def _car() -> CarSpec:
    return CarSpec(
        car_id="axle_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": _corner("PRESSURE_LF", "PRESSURE"),
            "PRESSURE_RF": _corner("PRESSURE_RF", "PRESSURE"),
            "PRESSURE_LR": _corner("PRESSURE_LR", "PRESSURE"),
            "PRESSURE_RR": _corner("PRESSURE_RR", "PRESSURE"),
        },
        compounds=(),
        source="test",
    )


def test_equal_axles_are_one_axis_each():
    space = SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "PRESSURE_LF": 18.0,
                "PRESSURE_RF": 18.0,
                "PRESSURE_LR": 16.0,
                "PRESSURE_RR": 16.0,
            }
        ),
    )

    assert space.keys == ("PRESSURE_FRONT", "PRESSURE_REAR")
    assert space.axis("PRESSURE_FRONT").members == ("PRESSURE_LF", "PRESSURE_RF")
    # 16 values per axle: the four-corner grid of 65 536 collapses to 256.
    assert space.candidate_count == 256


def test_a_point_is_written_to_both_corners():
    space = SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "PRESSURE_LF": 18.0,
                "PRESSURE_RF": 18.0,
                "PRESSURE_LR": 16.0,
                "PRESSURE_RR": 16.0,
            }
        ),
    )
    written = space.setup_for(space.point({"PRESSURE_FRONT": 17.0, "PRESSURE_REAR": 16.0}))

    assert written.get("PRESSURE_LF") == 17.0
    assert written.get("PRESSURE_RF") == 17.0
    assert written.get("PRESSURE_LR") == 16.0


def test_an_asymmetric_car_keeps_only_the_asymmetric_axle_per_corner():
    """A fitted setup whose front corners disagree — one at 20, one at 16 —
    does not satisfy the premise on that axle, so the front stays per-corner
    rather than guessing which corner the group should follow. The rear,
    whose corners agree, is still one axis."""
    space = SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "PRESSURE_LF": 20.0,
                "PRESSURE_RF": 16.0,
                "PRESSURE_LR": 16.0,
                "PRESSURE_RR": 16.0,
            }
        ),
    )

    assert space.keys == ("PRESSURE_LF", "PRESSURE_REAR", "PRESSURE_RF")
    assert not space.axis("PRESSURE_LF").members
    assert space.axis("PRESSURE_REAR").members == ("PRESSURE_LR", "PRESSURE_RR")


def test_one_change_moves_one_axle_not_one_corner():
    space = SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "PRESSURE_LF": 18.0,
                "PRESSURE_RF": 18.0,
                "PRESSURE_LR": 16.0,
                "PRESSURE_RR": 16.0,
            }
        ),
    )
    change = space.single_change(
        space.baseline,
        space.point({"PRESSURE_FRONT": 19.0, "PRESSURE_REAR": 16.0}),
    )

    assert change.parameter == "PRESSURE_FRONT"
    assert space.axis(change.parameter).members == ("PRESSURE_LF", "PRESSURE_RF")
