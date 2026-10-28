"""Tests for the one writer both routes to the car go through.

A change to the car is a contract, and there is only ever one standing
instruction. Two places make that change -- the loop, and the conversation's
`apply` -- and both write the instruction through this one function, so the two
cannot describe the change differently and neither leaves an older instruction
standing.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune.ac.setups import SetupValues
from acautotune.diagnosis import instruction as instruction_module
from acautotune.diagnosis.instruction import load
from acautotune.diagnosis.prescribe import Change


def _change() -> Change:
    return Change(
        parameter="ARB_FRONT",
        direction="softer",
        before_stored=4.0,
        after_stored=3.0,
        amount=1.0,
        expected="the front rolls less and the car turns in",
        counter_effect="the rear is less planted",
        sibling=("ARB_REAR", 5.0, 4.0),
    )


def _prescription():
    from acautotune.diagnosis.playbook import Prescription
    from acautotune.diagnosis.rules import Candidate

    candidate = Candidate(
        parameter="ARB_FRONT",
        change="softer",
        amount=1.0,
        amount_unit="click",
        expected="the front rolls less",
        counter_effect="the rear is less planted",
        signature=(
            __import__(
                "acautotune.diagnosis.rules", fromlist=["Signature"]
            ).Signature(measure="understeer_ratio", direction="falls"),
        ),
    )
    return (
        Prescription(
            rule_id="understeer-overall",
            mechanism="the front bar takes load off the outside front",
            candidates=(candidate,),
            falsifier="if the ratio does not fall, the bar was not the cause",
            prerequisites=(),
        ),
        candidate,
    )


@pytest.fixture
def written(tmp_path: Path, monkeypatch):
    """Write an instruction through the shared writer, into a scratch file."""
    target = tmp_path / "instruction.json"
    monkeypatch.setattr(instruction_module, "DEFAULT_PATH", target)

    from acautotune.cli import _write_the_instruction

    prescription, candidate = _prescription()
    path = _write_the_instruction(
        Namespace(car="bmw_z4_gt3"),
        _change(),
        prescription,
        candidate,
        SetupValues(values={"ARB_FRONT": 4.0, "ARB_REAR": 5.0}),
        Path("ac-20261027-214411.csv"),
        -0.033,
        "magione",
    )
    return path


def test_the_writer_writes_the_one_instruction(written: Path) -> None:
    assert written.is_file()

    again = load(written)

    assert again is not None
    assert again.car_id == "bmw_z4_gt3"
    assert again.track_id == "magione"
    assert again.rule_id == "understeer-overall"
    assert again.parameter == "ARB_FRONT"
    assert again.before == pytest.approx(4.0)
    assert again.after == pytest.approx(3.0)


def test_it_carries_what_the_rule_predicted(written: Path) -> None:
    again = load(written)

    assert again is not None
    assert [item.measure for item in again.expectations] == ["understeer_ratio"]
    assert again.expectations[0].direction == "falls"


def test_it_carries_the_time_layers_prediction(written: Path) -> None:
    again = load(written)

    assert again is not None
    assert again.predicted_s == pytest.approx(-0.033)


def test_it_names_every_adjustment_the_change_touches(written: Path) -> None:
    again = load(written)

    assert again is not None
    assert again.changes == (
        ("ARB_FRONT", 4.0, 3.0),
        ("ARB_REAR", 5.0, 4.0),
    )


def test_it_records_the_setup_the_change_was_made_from(written: Path) -> None:
    again = load(written)

    assert again is not None
    assert again.setup == {"ARB_FRONT": 4.0, "ARB_REAR": 5.0}


def test_it_names_the_session_it_came_from(written: Path) -> None:
    again = load(written)

    assert again is not None
    assert again.log == "ac-20261027-214411.csv"


def test_a_second_write_replaces_the_first(tmp_path: Path, monkeypatch) -> None:
    """There is one instruction at a time: a new prescription replaces the one
    standing, and the file does not grow."""
    target = tmp_path / "instruction.json"
    monkeypatch.setattr(instruction_module, "DEFAULT_PATH", target)

    from acautotune.cli import _write_the_instruction

    prescription, candidate = _prescription()
    setup = SetupValues(values={"ARB_FRONT": 4.0})
    first = _write_the_instruction(
        Namespace(car="bmw_z4_gt3"),
        _change(),
        prescription,
        candidate,
        setup,
        Path("ac-20261027-214411.csv"),
        None,
        "magione",
    )
    second = _write_the_instruction(
        Namespace(car="bmw_z4_gt3"),
        Change(
            parameter="WING_2",
            direction="more",
            before_stored=5.0,
            after_stored=6.0,
            amount=1.0,
            expected="more rear downforce",
            counter_effect="more drag",
        ),
        prescription,
        candidate,
        setup,
        Path("ac-20261027-214411.csv"),
        None,
        "magione",
    )

    assert first == second
    again = load(target)
    assert again is not None
    assert again.parameter == "WING_2"


def test_an_instruction_can_be_taken_back_and_is_named(written: Path) -> None:
    """The one it was goes back with it, so it can be named to the driver."""
    from acautotune.diagnosis.instruction import retract

    withdrawn = retract(written)

    assert withdrawn is not None
    assert withdrawn.parameter == "ARB_FRONT"
    assert withdrawn.changes == (("ARB_FRONT", 4.0, 3.0), ("ARB_REAR", 5.0, 4.0))
    assert not written.exists(), "a retracted instruction is not left standing"


def test_taking_back_an_instruction_that_is_not_there_is_not_an_error(
    tmp_path: Path,
) -> None:
    """No instruction is an absence, which is what the loop reports."""
    from acautotune.diagnosis.instruction import retract

    assert retract(tmp_path / "instruction.json") is None
