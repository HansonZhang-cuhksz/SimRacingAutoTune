"""The conversation closing its own loop.

A conversation that can prescribe but cannot say whether its own prescription
held is only half a conversation about tuning. The driver applies a change in
the conversation, drives, and comes back with the new session; the tool then
checks the change against the session it was made from and says what came of
it -- and gives the model the same numbers, so that an answer about whether it
worked is the tool's measurement and not an opinion.

The sessions are real ones: the recording of 27 October cut into two runs of
counted laps, which is what a change and the session after it look like on
disk. What is stood in for: the model's answer, which is not needed to check
that the tool measured the change and gave the measurement to the model.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.diagnosis import instruction as instruction_module
from acautotune.diagnosis.atlas import Atlas
from acautotune.diagnosis.instruction import Expectation, Instruction

ROOT = Path(__file__).resolve().parents[1]
FULL_LOG = ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"
AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not FULL_LOG.is_file() or not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the recorded log or the game is not on this machine",
)


@pytest.fixture(scope="module")
def two_sessions(tmp_path_factory) -> tuple[Path, Path]:
    """Two runs of counted laps from the recorded session.

    The first is the session the change was made from; the second is the one
    that followed it. Both are the game's own rows and columns.
    """
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    log = read_log(FULL_LOG)
    laps = analyse(log).valid_laps
    assert len(laps) >= 14, "the recorded log must hold fourteen laps for this test"

    folder = tmp_path_factory.mktemp("sessions")
    header = ",".join(log.columns)
    written: list[Path] = []
    for number, (first, last) in enumerate(((2, 7), (9, 14)), start=1):
        chosen = laps[first:last]
        lines = [header]
        for row in range(chosen[0].start_row, chosen[-1].end_row + 1):
            values = log.rows[row]
            lines.append(",".join("" if value is None else repr(value) for value in values))
        path = folder / f"ac-20261027-2145{number:02d}.csv"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        # The sidecar a bridge at 0.6.0 writes, so the session says whose car
        # it was. A log that says nothing is measured and not recorded, and
        # what these tests are about is the record.
        path.with_suffix(".meta").write_text(
            "min_height_m=0.055\n"
            "car_name=BMW Z4 GT3\n"
            "track_name=magione\n",
            encoding="utf-8",
            newline="\n",
        )
        written.append(path)
    return written[0], written[1]


def _instruction(log_name: str) -> Instruction:
    return Instruction(
        car_id="bmw_z4_gt3",
        track_id="magione",
        rule_id="understeer-entry",
        parameter="TOE_OUT_LF",
        before=5.0,
        after=4.0,
        log=log_name,
        written_at="2026-10-28T21:00:00",
        expectations=(
            Expectation(measure="entry_understeer_ratio", direction="falls"),
        ),
        sibling=("TOE_OUT_RF", 5.0, 4.0),
        expected="the front tyres point into the corner instead of scrubbing",
        counter_effect="less straight-line stability",
        setup={},
        predicted_s=-0.033,
    )


def _args(log: Path) -> Namespace:
    return Namespace(
        car="bmw_z4_gt3",
        at="magione",
        track="magione",
        layout="",
        file=str(log),
        install=None,
        documents=None,
        content_manager=None,
    )


def _check(paths, args, tmp_path: Path, monkeypatch):
    """Run the check on its own, with the instruction and the logs in place."""
    from acautotune.ac.cars import read_car

    spec = read_car(paths.install_root, "bmw_z4_gt3")
    atlas = Atlas.load(tmp_path / "atlas.json")
    return cli._check_the_prescribed_change(paths, args, spec, atlas), atlas


def _the_setup_the_session_ran(monkeypatch, values: dict[str, float]) -> None:
    """Say what setup the session ran.

    The game records the setup in the file it keeps, and no session on this
    machine ran a change that is not in the driver's own setup, so the record
    is supplied here.
    """
    from acautotune.ac.setups import SetupValues

    monkeypatch.setattr(
        cli, "session_setup", lambda *a, **k: SetupValues(values=values)
    )


def test_the_change_is_checked_against_the_session_that_followed_it(
    two_sessions, tmp_path: Path, monkeypatch
) -> None:
    """The conversation says what came of the change it prescribed."""
    from acautotune.paths import discover

    before, after = two_sessions
    monkeypatch.setattr(
        instruction_module, "DEFAULT_PATH", tmp_path / "instruction.json"
    )
    instruction_module.write(
        instruction_module.DEFAULT_PATH, _instruction(before.name)
    )
    _the_setup_the_session_ran(monkeypatch, {"TOE_OUT_LF": 4.0})

    paths = discover()
    checked, atlas = _check(paths, _args(after), tmp_path, monkeypatch)

    assert checked is not None
    lines, numbers, recorded = checked
    text = " ".join(lines)
    assert "TOE_OUT_LF 5 -> 4" in text
    assert "understeer-entry" in text
    assert any(name == "lap_time_change_s" for name, _value in numbers)
    assert recorded is True


def test_the_check_is_kept_in_the_atlas(two_sessions, tmp_path: Path, monkeypatch) -> None:
    """What the change was worth is kept, so the next prescription can see it."""
    from acautotune.paths import discover

    before, after = two_sessions
    monkeypatch.setattr(
        instruction_module, "DEFAULT_PATH", tmp_path / "instruction.json"
    )
    instruction_module.write(
        instruction_module.DEFAULT_PATH, _instruction(before.name)
    )
    _the_setup_the_session_ran(monkeypatch, {"TOE_OUT_LF": 4.0})

    paths = discover()
    _check(paths, _args(after), tmp_path, monkeypatch)

    atlas = Atlas.load(tmp_path / "atlas.json")
    assert len(atlas.responses) == 1
    response = atlas.responses[0]
    assert response.parameter == "TOE_OUT_LF"
    assert response.before == pytest.approx(5.0)
    assert response.after == pytest.approx(4.0)
    assert response.verdict in ("confirmed", "partly confirmed", "falsified", "unclear")


def test_nothing_is_checked_when_the_session_is_the_one_the_change_was_made_from(
    two_sessions, tmp_path: Path, monkeypatch
) -> None:
    """There is no second session yet, so there is nothing to check."""
    from acautotune.paths import discover

    before, _after = two_sessions
    monkeypatch.setattr(
        instruction_module, "DEFAULT_PATH", tmp_path / "instruction.json"
    )
    instruction_module.write(
        instruction_module.DEFAULT_PATH, _instruction(before.name)
    )

    paths = discover()
    checked, atlas = _check(paths, _args(before), tmp_path, monkeypatch)

    assert checked is None
    assert not atlas.responses


def test_nothing_is_checked_when_there_is_no_instruction(
    two_sessions, tmp_path: Path, monkeypatch
) -> None:
    """Without a prescription there is nothing to check against."""
    from acautotune.paths import discover

    _before, after = two_sessions
    monkeypatch.setattr(
        instruction_module, "DEFAULT_PATH", tmp_path / "instruction.json"
    )

    paths = discover()
    checked, atlas = _check(paths, _args(after), tmp_path, monkeypatch)

    assert checked is None
    assert not atlas.responses


def test_a_session_without_the_change_in_it_is_not_recorded(
    two_sessions, tmp_path: Path, monkeypatch
) -> None:
    """The game recorded the setup the session ran, and it did not have the
    change in it, so the session says nothing about the change."""
    from acautotune.paths import discover

    before, after = two_sessions
    monkeypatch.setattr(
        instruction_module, "DEFAULT_PATH", tmp_path / "instruction.json"
    )
    instruction_module.write(
        instruction_module.DEFAULT_PATH, _instruction(before.name)
    )
    _the_setup_the_session_ran(monkeypatch, {"TOE_OUT_LF": 5.0})

    paths = discover()
    checked, atlas = _check(paths, _args(after), tmp_path, monkeypatch)

    assert checked is not None
    lines, numbers, recorded = checked
    assert "was not in the car" in " ".join(lines)
    assert not numbers
    assert recorded is False
    assert not atlas.responses, "a session without the change says nothing about it"


def test_a_session_with_nothing_to_change_is_still_talkable_about(
    two_sessions, tmp_path: Path, monkeypatch
) -> None:
    """A plan that made nothing must not break the facts the model is given.

    The rule book can decline to make anything: the car may be where it can
    go. A conversation about that session is still a conversation worth
    having, and the facts for it must be built without a change in them.
    """
    from acautotune.assistant.facts import Material, for_the_driver

    facts = for_the_driver(
        Material(
            car_id="bmw_z4_gt3",
            measurements=(("understeer_ratio", 1.18),),
            laps=4,
            change="",
            worth_s=None,
        )
    )

    assert "the change the tool would make" not in " ".join(facts.lines)


def test_the_facts_carry_what_came_of_the_change() -> None:
    """The model is told the measurement, and held to its numbers."""
    from acautotune.assistant.facts import Material, for_the_driver

    facts = for_the_driver(
        Material(
            car_id="bmw_z4_gt3",
            measurements=(("understeer_ratio", 1.18),),
            laps=4,
            check=(
                "the change that was prescribed: TOE_OUT_LF 5 -> 4, by the rule "
                "understeer-entry.",
                "the entry_understeer_ratio went 1.5772 -> 1.3593 (falls, as "
                "predicted).",
            ),
            check_numbers=(("entry_understeer_ratio_before", 1.5772),),
        )
    )

    text = " ".join(facts.lines)
    assert "what came of the change that was prescribed" in text
    assert "TOE_OUT_LF 5 -> 4" in text
    assert facts.numbers["entry_understeer_ratio_before"] == pytest.approx(1.5772)
