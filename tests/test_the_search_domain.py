"""The search domain: a run names the adjustments it will move.

A real car declares fifty parameters and no evening of stints certifies a
claim over all of them. Naming the domain is the caller's decision, the
certificate records it as an assumption, and a parameter the car does not
declare is refused rather than silently ignored.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.test_optimizer import _spec

from acautotune.ac.setups import SetupValues
from acautotune.optimization.search import SearchSpace, SearchSpaceError


def _setup() -> SetupValues:
    return SetupValues(values={"PRESSURE_LF": 1.0, "SPRING_RATE_LF": 1.0})


def test_a_named_domain_holds_only_those_parameters() -> None:
    space = SearchSpace.from_car(_spec(), _setup(), keys=["PRESSURE_LF"])

    assert space.keys == ("PRESSURE_LF",)
    assert space.candidate_count == 3
    assert space.point({"PRESSURE_LF": 2.0}).values == (2.0,)


def test_the_domain_keeps_the_hard_tuning_order() -> None:
    space = SearchSpace.from_car(
        _spec(), _setup(), keys=["SPRING_RATE_LF", "PRESSURE_LF"]
    )

    # Pressures come before springs whatever order they were named in.
    assert space.keys == ("PRESSURE_LF", "SPRING_RATE_LF")


def test_the_shape_of_the_setup_is_untouched_by_the_domain() -> None:
    """A run that moves one parameter still writes the whole setup back, so
    the parameters outside the domain keep the values the car had."""
    space = SearchSpace.from_car(_spec(), _setup(), keys=["PRESSURE_LF"])
    written = space.setup_for(space.point({"PRESSURE_LF": 0.0}))

    assert written.get("PRESSURE_LF") == 0.0
    assert written.get("SPRING_RATE_LF") == 1.0


def test_an_undeclared_parameter_is_refused_by_name() -> None:
    with pytest.raises(SearchSpaceError, match="WING_ANGLE"):
        SearchSpace.from_car(_spec(), _setup(), keys=["PRESSURE_LF", "WING_ANGLE"])


def test_an_empty_domain_is_refused() -> None:
    with pytest.raises(SearchSpaceError, match="empty"):
        SearchSpace.from_car(_spec(), _setup(), keys=[])


def test_a_parameter_outside_the_domain_is_not_required_in_the_setup() -> None:
    """Only the domain's values have to be in the setup. A car whose stored
    camber is unreadable can still have its pressures searched."""
    space = SearchSpace.from_car(
        _spec(),
        SetupValues(values={"PRESSURE_LF": 1.0}),
        keys=["PRESSURE_LF"],
    )
    assert space.keys == ("PRESSURE_LF",)
    assert Path(".").exists()
