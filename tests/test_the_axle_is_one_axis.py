"""The axle premise: one setting per axle, where the premise holds.

The springs and dampers on an axle are one setting — the sweep already moves
both corners at once for that reason. The search does the same: where the
fitted corners agree, the axle is one axis, and a run explores front and rear
rather than a car with one soft corner and one stiff, which is an asymmetry
the premise rules out, not a setup worth a stint. Tyre pressures remain
per-corner so asymmetric track demands can be met.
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
            "SPRING_RATE_LF": _corner("SPRING_RATE_LF", "SPRING_RATE"),
            "SPRING_RATE_RF": _corner("SPRING_RATE_RF", "SPRING_RATE"),
            "SPRING_RATE_LR": _corner("SPRING_RATE_LR", "SPRING_RATE"),
            "SPRING_RATE_RR": _corner("SPRING_RATE_RR", "SPRING_RATE"),
        },
        compounds=(),
        source="test",
    )


def test_equal_axles_are_one_axis_each():
    space = SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "SPRING_RATE_LF": 18.0,
                "SPRING_RATE_RF": 18.0,
                "SPRING_RATE_LR": 16.0,
                "SPRING_RATE_RR": 16.0,
            }
        ),
    )

    assert space.keys == ("SPRING_RATE_FRONT", "SPRING_RATE_REAR")
    assert space.axis("SPRING_RATE_FRONT").members == ("SPRING_RATE_LF", "SPRING_RATE_RF")
    # 16 values per axle: the four-corner grid of 65 536 collapses to 256.
    assert space.candidate_count == 256


def test_a_point_is_written_to_both_corners():
    space = SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "SPRING_RATE_LF": 18.0,
                "SPRING_RATE_RF": 18.0,
                "SPRING_RATE_LR": 16.0,
                "SPRING_RATE_RR": 16.0,
            }
        ),
    )
    written = space.setup_for(space.point({"SPRING_RATE_FRONT": 17.0, "SPRING_RATE_REAR": 16.0}))

    assert written.get("SPRING_RATE_LF") == 17.0
    assert written.get("SPRING_RATE_RF") == 17.0
    assert written.get("SPRING_RATE_LR") == 16.0


def test_an_asymmetric_car_keeps_only_the_asymmetric_axle_per_corner():
    """A fitted setup whose front corners disagree — one at 20, one at 16 —
    does not satisfy the premise on that axle, so the front stays per-corner
    rather than guessing which corner the group should follow. The rear,
    whose corners agree, is still one axis."""
    space = SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "SPRING_RATE_LF": 20.0,
                "SPRING_RATE_RF": 16.0,
                "SPRING_RATE_LR": 16.0,
                "SPRING_RATE_RR": 16.0,
            }
        ),
    )

    assert space.keys == ("SPRING_RATE_LF", "SPRING_RATE_REAR", "SPRING_RATE_RF")
    assert not space.axis("SPRING_RATE_LF").members
    assert space.axis("SPRING_RATE_REAR").members == ("SPRING_RATE_LR", "SPRING_RATE_RR")


def test_one_change_moves_one_axle_not_one_corner():
    space = SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "SPRING_RATE_LF": 18.0,
                "SPRING_RATE_RF": 18.0,
                "SPRING_RATE_LR": 16.0,
                "SPRING_RATE_RR": 16.0,
            }
        ),
    )
    change = space.single_change(
        space.baseline,
        space.point({"SPRING_RATE_FRONT": 19.0, "SPRING_RATE_REAR": 16.0}),
    )

    assert change.parameter == "SPRING_RATE_FRONT"
    assert space.axis(change.parameter).members == ("SPRING_RATE_LF", "SPRING_RATE_RF")
