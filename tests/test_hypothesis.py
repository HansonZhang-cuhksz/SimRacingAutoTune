"""Which hypothesis a change is testing.

The same change can be prescribed by several rules, for different symptoms,
and the rules predict different things from it. The front springs made
softer are what the understeer rule asks for and what the bottoming rule
asks for: one says the understeer falls, the other says the car stops
bottoming out. A verification that takes whichever rule happens to come
first is testing a prediction nobody made.

These tests are about the tool finding the rules that proposed a change,
in the direction it actually went, in the rule's own words.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car
from acautotune.diagnosis.prescribe import hypotheses
from acautotune.diagnosis.rules import default_rules

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
HAS_CAR = (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir()

pytestmark = pytest.mark.skipif(not HAS_CAR, reason="the car is not on this machine")


@pytest.fixture(scope="module")
def z4():
    return read_car(AC_ROOT, "bmw_z4_gt3")


@pytest.fixture(scope="module")
def rules():
    return default_rules()


def test_one_change_is_proposed_by_more_than_one_rule(z4, rules) -> None:
    """The ambiguity is real, and the tool has to be told which rule it is."""
    parameter = z4.parameters["SPRING_RATE_LF"]
    found = hypotheses(parameter, rules, 170.0, 160.0)

    ids = {rule.id for rule, _ in found}
    assert len(ids) > 1, ids
    assert "understeer-overall" in ids


def test_the_rules_predict_different_things(z4, rules) -> None:
    """Two rules proposing the same change do not predict the same thing."""
    parameter = z4.parameters["SPRING_RATE_LF"]
    found = hypotheses(parameter, rules, 170.0, 160.0)

    claims = {
        rule.id: tuple(item.measure for item in candidate.signature)
        for rule, candidate in found
    }
    assert len(set(claims.values())) > 1, claims


def test_the_other_direction_is_a_different_set_of_rules(z4, rules) -> None:
    parameter = z4.parameters["SPRING_RATE_LF"]
    softer = {rule.id for rule, _ in hypotheses(parameter, rules, 170.0, 160.0)}
    stiffer = {rule.id for rule, _ in hypotheses(parameter, rules, 160.0, 170.0)}

    assert softer and stiffer
    assert softer != stiffer


def test_a_rule_that_proposes_the_other_way_is_not_in_the_list(z4, rules) -> None:
    parameter = z4.parameters["ARB_FRONT"]
    found = hypotheses(parameter, rules, 4.0, 1.0)

    for rule, candidate in found:
        assert candidate.change == "softer", (rule.id, candidate.change)


def test_the_direction_is_read_in_the_rules_own_words(z4, rules) -> None:
    """A rule that says "more camber" is understood, not read as "softer".

    The Z4 GT3 declares its camber between -5 and -0.5 degrees, so more
    camber is the more negative end of the range, and the stored value goes
    down when the camber goes up.
    """
    parameter = z4.parameters["CAMBER_LF"]
    more = {rule.id for rule, _ in hypotheses(parameter, rules, -27.0, -37.0)}
    less = {rule.id for rule, _ in hypotheses(parameter, rules, -27.0, -17.0)}

    assert more and less
    assert more != less
