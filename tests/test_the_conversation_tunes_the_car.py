"""What the conversation does when the driver says to apply the change.

The conversation's job is to talk about the car. The word `apply` is the point
where it stops talking and changes the car, and that is the half of the goal
that is not the explanation: a conversation that can only describe a setup
cannot tune one.

Three things have to be true when it does. What is written is the change the
*tool* decided on, never a number the model said. The standing instruction is
written with it, through the same writer the loop uses, so a session driven
afterwards is checked against this change. And the change reaches the car by
both routes it can: the setup file, and the app in the running session when
there is one.

The game is stood in for: the two calls that touch it. What is real: the
decision, the file that is written, the instruction that is written with it,
and the car's own setup file as it is read.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.ac.setups import read_setup
from acautotune.diagnosis import instruction as instruction_module
from acautotune.diagnosis.playbook import Plan
from acautotune.diagnosis.prescribe import Change

ROOT = Path(__file__).resolve().parents[1]
AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


def _change() -> Change:
    """A change the tool decided on: the front bar softer, with the rear bar
    moving with it because the rule moves both."""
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
    from acautotune.diagnosis.rules import Candidate, Signature

    candidate = Candidate(
        parameter="ARB_FRONT",
        change="softer",
        amount=1.0,
        amount_unit="click",
        expected="the front rolls less",
        counter_effect="the rear is less planted",
        signature=(Signature(measure="understeer_ratio", direction="falls"),),
    )
    return candidate


def _plan() -> Plan:
    from acautotune.diagnosis.playbook import Prescription

    return Plan(
        prescription=Prescription(
            rule_id="understeer-overall",
            mechanism="the front bar takes load off the outside front",
            candidates=(_prescription(),),
            falsifier="if the ratio does not fall, the bar was not the cause",
            prerequisites=(),
        ),
        change=_change(),
        candidate=_prescription(),
        skipped=(),
        worth_s=-0.033,
    )


def _args(**overrides) -> Namespace:
    """The arguments the conversation command is given.

    The conversation names the track with `--at` and has no `--track`, so the
    namespace here has no `track` either. A function that reads one it was not
    given fails here rather than in front of the driver.
    """
    values = {
        "car": "bmw_z4_gt3",
        "at": "magione",
        "file": str(ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"),
        "install": None,
        "documents": None,
        "content_manager": None,
    }
    values.update(overrides)
    return Namespace(**values)


@pytest.fixture(autouse=True)
def no_game(monkeypatch):
    """The game is not running, so nothing is asked of it.

    The two calls that touch the game are stood in for: whether a session is
    published, and the app's answer. What is real is everything else.
    """
    import acautotune.reference.csp as csp
    import acautotune.reference.session as session

    asked: list[tuple[str, float, int]] = []
    monkeypatch.setattr(csp, "published", lambda: False)

    def _ask(parameter: str, value: float, request: int):
        asked.append((parameter, value, request))
        return {"result": "applied"}

    monkeypatch.setattr(session, "ask_for_the_setup_change", _ask)
    return type("Asked", (), {"asked": asked})()


def test_the_change_is_written_as_a_setup_file(no_real_state, no_game) -> None:
    """The driver is left with a file they can load, carrying the change."""
    target = cli._apply_the_change(cli._paths(_args()), _args(), _plan())

    assert target is not None
    assert target.is_file()
    written = read_setup(target)
    assert written.get("ARB_FRONT") == pytest.approx(3.0)
    # The other corner of the axle comes with it, because the rule moves both.
    assert written.get("ARB_REAR") == pytest.approx(4.0)
    # In the track's own folder, where the loop puts its files too, so the
    # driver finds both routes' files in one place.
    assert target.parent == no_real_state / "setups" / "bmw_z4_gt3" / "magione"


def test_the_change_is_never_written_into_the_file_the_game_keeps(
    no_real_state, no_game
) -> None:
    """A new file, and only a new file.

    The game's own file is the driver's saved setup, and overwriting it is not
    what was asked for: the driver is shown a file to load.
    """
    before = read_setup(no_real_state / "setups" / "bmw_z4_gt3" / "generic" / "last.ini")

    cli._apply_the_change(cli._paths(_args()), _args(), _plan())

    after = read_setup(no_real_state / "setups" / "bmw_z4_gt3" / "generic" / "last.ini")
    assert after.values == before.values, "the file the game keeps is not overwritten"


def test_the_instruction_is_written_with_the_change(no_real_state, no_game) -> None:
    """One standing instruction, and it names the change that was written."""
    from acautotune.diagnosis.instruction import load

    cli._apply_the_change(cli._paths(_args()), _args(), _plan())

    standing = load(instruction_module.DEFAULT_PATH)
    assert standing is not None
    assert standing.parameter == "ARB_FRONT"
    assert standing.before == pytest.approx(4.0)
    assert standing.after == pytest.approx(3.0)
    assert standing.rule_id == "understeer-overall"
    assert standing.changes == (
        ("ARB_FRONT", 4.0, 3.0),
        ("ARB_REAR", 5.0, 4.0),
    )


def test_the_change_is_asked_for_in_the_running_session(
    no_real_state, no_game, monkeypatch
) -> None:
    """When a session is running, the app is asked to make the change there."""
    import acautotune.reference.csp as csp

    monkeypatch.setattr(csp, "published", lambda: True)

    cli._apply_the_change(cli._paths(_args()), _args(), _plan())

    assert no_game.asked, "the app in the game was asked"
    parameter, value, _request = no_game.asked[0]
    assert parameter == "ARB_FRONT"
    assert value == pytest.approx(3.0)


def test_nothing_is_asked_of_the_game_when_no_session_is_running(
    no_real_state, no_game
) -> None:
    """There is no session for the change to be made in, so none is asked for."""
    cli._apply_the_change(cli._paths(_args()), _args(), _plan())

    assert not no_game.asked


def test_nothing_is_written_when_there_is_nothing_to_apply(no_real_state, no_game) -> None:
    """No plan, no file, and no instruction either."""
    from acautotune.diagnosis.instruction import load

    target = cli._apply_the_change(cli._paths(_args()), _args(), Plan())

    assert target is None
    assert load(instruction_module.DEFAULT_PATH) is None
    written = list((no_real_state / "setups" / "bmw_z4_gt3" / "generic").glob("*.ini"))
    assert [path.name for path in written] == ["last.ini"], (
        "only the copy of the driver's own setup is there"
    )


def test_the_change_is_written_when_no_track_is_named(no_real_state, no_game) -> None:
    """The track is optional, and the driver may not name one.

    The change was still decided on, and it is still the driver's to load. The
    file goes in the car's own folder, because there is no track folder to put
    it in.
    """
    from acautotune.diagnosis.instruction import load

    args = _args(at="")
    target = cli._apply_the_change(cli._paths(args), args, _plan())

    assert target is not None
    assert target.parent == no_real_state / "setups" / "bmw_z4_gt3" / "generic"
    standing = load(instruction_module.DEFAULT_PATH)
    assert standing is not None
    assert standing.parameter == "ARB_FRONT"
