"""Tests for the facts the conversation is given, and the numbers it is held to.

The model may not state a number that is not in the facts. So the facts are the
contract, and the subtle part of a contract is what it does not contain: a grip
that could not be measured is left out rather than set to zero, and a change the
time layer has nothing to say about is left out rather than priced at nothing.
An absence is not a measurement, and a model given a zero will faithfully report
a zero.
"""

from __future__ import annotations

from acautotune.assistant.facts import Material, for_the_driver


def test_the_measurements_are_the_numbers_the_tool_took() -> None:
    facts = for_the_driver(
        Material(
            car_id="bmw_z4_gt3",
            measurements=(("understeer_ratio", 1.0929), ("front_roll_share", 0.5691)),
            laps=17,
        )
    )

    assert facts.numbers["understeer_ratio"] == 1.0929
    assert facts.numbers["front_roll_share"] == 0.5691
    assert "The car is a bmw_z4_gt3." in facts.lines
    assert any("1.0929" in line for line in facts.lines)


def test_a_grip_that_was_not_measured_is_not_a_grip_of_zero() -> None:
    facts = for_the_driver(Material(car_id="bmw_z4_gt3", laps=17))

    assert "grip" not in facts.numbers
    assert not any("grip" in line for line in facts.lines)


def test_a_grip_that_was_measured_is_carried_and_counted() -> None:
    facts = for_the_driver(Material(car_id="bmw_z4_gt3", laps=17, grip=1.1968))

    assert facts.numbers["grip"] == 1.1968
    assert any("1.197" in line for line in facts.lines)


def test_a_change_the_model_cannot_price_carries_no_price() -> None:
    facts = for_the_driver(
        Material(
            car_id="bmw_z4_gt3",
            laps=17,
            change="TOE_OUT_LF 5 -> 4, by the rule understeer-entry",
            worth_s=None,
        )
    )

    assert "lap_time_worth_of_the_change" not in facts.numbers
    assert not any("time layer" in line for line in facts.lines)
    assert any("TOE_OUT_LF 5 -> 4" in line for line in facts.lines)


def test_a_priced_change_says_which_way_and_by_how_much() -> None:
    faster = for_the_driver(
        Material(car_id="bmw_z4_gt3", change="WING_2 5 -> 6", worth_s=-0.033)
    )
    slower = for_the_driver(
        Material(car_id="bmw_z4_gt3", change="WING_2 5 -> 6", worth_s=0.033)
    )

    assert faster.numbers["lap_time_worth_of_the_change"] == 0.033
    assert any("0.033 seconds a lap faster" in line for line in faster.lines)
    assert any("0.033 seconds a lap slower" in line for line in slower.lines)


def test_a_sweep_is_carried_with_its_fastest_value() -> None:
    facts = for_the_driver(
        Material(
            car_id="bmw_z4_gt3",
            sweeps=(("PRESSURE_LF", "2026-10-29", 3, 26.0, 71.6),),
        )
    )

    assert facts.numbers["the_fastest_pressure_lf"] == 26.0
    assert any("3 values" in line and "71.600" in line for line in facts.lines)


def test_the_history_of_this_car_is_carried_when_there_is_one() -> None:
    facts = for_the_driver(
        Material(
            car_id="bmw_z4_gt3",
            history=("2026-10-26  ARB_FRONT 4 -> 1  (partly confirmed)",),
        )
    )

    assert any("what this car has already been told here" in line for line in facts.lines)
    assert any("ARB_FRONT 4 -> 1" in line for line in facts.lines)


def test_no_history_adds_no_heading() -> None:
    facts = for_the_driver(Material(car_id="bmw_z4_gt3", laps=4))

    assert not any("already been told" in line for line in facts.lines)
