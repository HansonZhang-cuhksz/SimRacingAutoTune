"""The standing instruction: the one prescription that is out.

A prescription that asks the driver to drive is a contract. The contract
is written down when it is made, and the check that follows the session is
made against it, so the thing that is checked is the thing that was asked
for -- the same adjustment, the same direction, the same rule, the same
prediction, and the session the prescription came from.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from acautotune.diagnosis.instruction import (
    Expectation,
    Instruction,
    InstructionError,
    load,
    write,
)


def _instruction() -> Instruction:
    return Instruction(
        car_id="bmw_z4_gt3",
        track_id="magione",
        rule_id="understeer-overall",
        parameter="SPRING_RATE_LF",
        before=160.0,
        after=150.0,
        log="ac-20261026-180715.csv",
        written_at="2026-10-26T18:38:28",
        expectations=(
            Expectation(measure="understeer_ratio", direction="falls"),
            Expectation(measure="front_roll_share", direction="falls"),
        ),
        sibling=("SPRING_RATE_RF", 160.0, 150.0),
        expected="More front mechanical grip across the whole speed range.",
        counter_effect="The car rolls more in the corners.",
    )


def test_a_missing_instruction_is_no_instruction(tmp_path: Path) -> None:
    assert load(tmp_path / "instruction.json") is None


def test_an_instruction_survives_a_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "instruction.json"
    write(path, _instruction())

    again = load(path)

    assert again is not None
    assert again.rule_id == "understeer-overall"
    assert again.parameter == "SPRING_RATE_LF"
    assert again.before == 160.0
    assert again.after == 150.0
    assert again.log == "ac-20261026-180715.csv"
    assert again.sibling == ("SPRING_RATE_RF", 160.0, 150.0)
    assert [item.measure for item in again.expectations] == [
        "understeer_ratio",
        "front_roll_share",
    ]


def test_the_file_is_readable_json(tmp_path: Path) -> None:
    path = tmp_path / "instruction.json"
    write(path, _instruction())

    document = json.loads(path.read_text(encoding="utf-8"))

    assert document["rule_id"] == "understeer-overall"
    assert document["expectations"][0]["direction"] == "falls"


def test_a_broken_instruction_is_an_error(tmp_path: Path) -> None:
    """A broken contract is not quietly treated as no contract."""
    path = tmp_path / "instruction.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(InstructionError):
        load(path)


def test_an_instruction_without_a_rule_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "instruction.json"
    path.write_text(
        json.dumps({"car_id": "bmw_z4_gt3"}), encoding="utf-8"
    )

    with pytest.raises(InstructionError):
        load(path)


def test_it_knows_which_change_it_is(tmp_path: Path) -> None:
    instruction = _instruction()

    assert instruction.describes("SPRING_RATE_LF", 160.0, 150.0)
    assert instruction.describes("spring_rate_lf", 160.0, 150.0)
    assert not instruction.describes("SPRING_RATE_LF", 170.0, 150.0)
    assert not instruction.describes("ARB_FRONT", 160.0, 150.0)


def test_it_names_every_adjustment_it_changes(tmp_path: Path) -> None:
    """The change to the whole axle is part of the instruction."""
    instruction = _instruction()

    assert instruction.changes == (
        ("SPRING_RATE_LF", 160.0, 150.0),
        ("SPRING_RATE_RF", 160.0, 150.0),
    )


def test_the_time_layers_prediction_goes_with_the_instruction(tmp_path: Path) -> None:
    """What the model said the change was worth is written down with the
    instruction, so that the session which follows can score the model."""
    path = tmp_path / "instruction.json"
    instruction = _instruction()
    with_prediction = Instruction(
        **{**instruction.__dict__, "predicted_s": -0.033}
    )

    write(path, with_prediction)
    again = load(path)

    assert again is not None
    assert again.predicted_s == pytest.approx(-0.033)


def test_an_instruction_from_before_the_time_layer_still_loads(tmp_path: Path) -> None:
    """An older instruction carries no prediction, and that is an absence and
    not a fault."""
    path = tmp_path / "instruction.json"
    write(path, _instruction())

    again = load(path)

    assert again is not None
    assert again.predicted_s is None

# --- the instruction and the drive have to agree ---------------------------


def test_an_instruction_that_describes_the_change_says_nothing() -> None:
    from acautotune.diagnosis.instruction import says_something_else

    assert says_something_else(_instruction(), "SPRING_RATE_LF", 160.0, 150.0) is None


def test_an_instruction_that_names_another_change_is_reported() -> None:
    """A session checked against a prescription nobody made is how a tool
    reports a result for a change that was never asked for."""
    from acautotune.diagnosis.instruction import says_something_else

    said = says_something_else(_instruction(), "ARB_FRONT", 4.0, 3.0)

    assert said is not None
    assert "SPRING_RATE_LF" in said
    assert "ARB_FRONT" in said
    assert "disagree" in said


def test_the_same_adjustment_in_another_direction_is_reported() -> None:
    from acautotune.diagnosis.instruction import says_something_else

    said = says_something_else(_instruction(), "SPRING_RATE_LF", 150.0, 160.0)

    assert said is not None


def test_no_instruction_is_not_a_disagreement() -> None:
    """The first round of a loop has not written one yet, and that is a
    different case from two records that contradict each other."""
    from acautotune.diagnosis.instruction import says_something_else

    assert says_something_else(None, "ARB_FRONT", 4.0, 3.0) is None
