"""The conversation can have the car drive, and be measured again.

A conversation that can only describe a session cannot tune a car. The word
`drive` is the point where the conversation stops talking and puts the car on
the track, and the session that comes back is measured and becomes the
conversation's new subject.

What is stood in for: the game. The rig holds the four calls that touch it,
so a test supplies a rig whose drive hands back a recorded log, and the
conversation's own control flow -- the drive, the re-measurement, the check of
the change against the session that followed it -- runs for real.

What is real: the reading of the log, the diagnosis, the plan, the facts the
model is given, and the instruction that is written with the change.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.reference.session import DriveError, DriveReport

ROOT = Path(__file__).resolve().parents[1]
AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


class _Rig:
    """A rig whose drive hands back a log."""

    def __init__(self, log: Path) -> None:
        self.log = log
        self.restarts = 0
        self.asked: list[tuple[str, float]] = []

    def wait(self, timeout_s, hint=""):
        return object()

    def restart(self) -> None:
        self.restarts += 1

    def drive(self, laps, folder, previous):
        return DriveReport(laps=[71600, 71500], best_ms=71500, log=self.log)

    def ask(self, parameter, value, request):
        self.asked.append((parameter, value))
        return {"result": "applied"}

    def close(self) -> None:
        pass


def _args(**overrides) -> Namespace:
    values = {
        "car": "bmw_z4_gt3",
        "at": "magione",
        "file": str(ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"),
        "laps": 2,
        "wait": 30,
        "install": None,
        "documents": None,
        "content_manager": None,
        "car_index": 0,
    }
    values.update(overrides)
    return Namespace(**values)


def test_the_conversation_can_ask_the_car_to_drive() -> None:
    """The word is there, and the conversation tells the driver about it.

    The conversation's own body is `_assistant_chat`, because `cmd_chat`
    routes between the assistant and the agent before anything is read.
    """
    assert cli.DRIVE_COMMAND == "drive"
    source = __import__("inspect").getsource(cli._assistant_chat)

    assert "DRIVE_COMMAND" in source
    assert "_drive_and_measure_again" in source


def test_a_drive_restarts_the_session_first() -> None:
    """A stint that inherits the laps of the one before it measures the wrong
    car."""
    from acautotune.assistant import driving

    rig = _Rig(Path("var/telemetry/after.csv"))
    folder = Path("var/telemetry")

    outcome = driving.drive_the_car(
        rig, folder, 2, previous_log=Path("var/telemetry/before.csv"),
        on_session_restarted=rig.restart,
    )

    assert rig.restarts == 1
    assert outcome.laps == 2
    assert outcome.best_s == pytest.approx(71.5)


def test_the_car_is_handed_back_after_the_stint() -> None:
    """The car must not go on lapping while nobody is watching."""
    from acautotune.assistant import driving
    from acautotune.reference import channel

    rig = _Rig(Path("var/telemetry/after.csv"))
    driving.drive_the_car(rig, Path("var/telemetry"), 2)

    assert channel.read_drive() is False


def test_a_drive_that_fails_says_why() -> None:
    """A drive that could not happen is a fault to report, not a silent no."""

    class _Failing(_Rig):
        def drive(self, laps, folder, previous):
            raise DriveError("the game counted 0 laps and then nothing")

    from acautotune.assistant import driving

    outcome = driving.drive_the_car(_Failing(Path("x")), Path("var/telemetry"), 2)

    assert outcome.log is None
    assert "counted 0 laps" in outcome.reason


def test_the_standing_change_is_put_back_into_the_car_before_it_drives(
    no_real_state, monkeypatch
) -> None:
    """A session that starts again takes its setup from the garage.

    So a change made in the running session is gone the moment the session is
    replaced, and the stint that follows measures a car that never had it.
    Measured on this machine: the front toe was changed, the car drove six
    laps, and the session after that ran the toe the game had saved all
    along.
    """
    from acautotune.diagnosis import instruction as instruction_module

    asked: list[tuple[str, float]] = []

    def _ask(change) -> None:
        asked.append((change.parameter, change.after_stored))

    monkeypatch.setattr(cli, "_ask_the_game_to_make_the_change", _ask)
    monkeypatch.setattr(
        "acautotune.reference.csp.published", lambda index=0: True
    )
    instruction_module.write(
        instruction_module.DEFAULT_PATH,
        instruction_module.Instruction(
            car_id="bmw_z4_gt3",
            track_id="magione",
            rule_id="understeer-entry",
            parameter="TOE_OUT_LF",
            before=5.0,
            after=4.0,
            log="ac-20261029-223927.csv",
            written_at="2026-10-30T00:00:00",
        ),
    )

    cli._carry_the_standing_change_into_the_car(cli._paths(_args()), _args())

    assert ("TOE_OUT_LF", 4.0) in asked


def test_nothing_is_carried_when_there_is_no_standing_change(
    no_real_state, monkeypatch
) -> None:
    """No instruction means no change to carry, and the app is not asked."""
    from acautotune.diagnosis import instruction as instruction_module

    asked: list[tuple[str, float]] = []
    monkeypatch.setattr(
        cli,
        "_ask_the_game_to_make_the_change",
        lambda change: asked.append((change.parameter, change.after_stored)),
    )
    monkeypatch.setattr(
        "acautotune.reference.csp.published", lambda index=0: True
    )
    instruction_module.write(
        instruction_module.DEFAULT_PATH,
        instruction_module.Instruction(
            car_id="bmw_z4_gt3",
            track_id="magione",
            rule_id="understeer-entry",
            parameter="TOE_OUT_LF",
            before=5.0,
            after=4.0,
            log="ac-20261029-223927.csv",
            written_at="2026-10-30T00:00:00",
        ),
    )
    instruction_module.retract(instruction_module.DEFAULT_PATH)

    cli._carry_the_standing_change_into_the_car(cli._paths(_args()), _args())

    assert asked == []


def test_the_conversation_continues_with_the_session_the_car_drove(
    no_real_state, monkeypatch, tmp_path: Path
) -> None:
    """After a drive, the conversation's subject is the session that was driven.

    This is the half that makes the conversation a loop rather than a
    description: the diagnosis, the plan and the facts the model is given are
    all made from the new session, and the change that was prescribed is
    checked against it.
    """
    args = _args()
    paths = cli._paths(args)
    from acautotune.diagnosis.atlas import Atlas

    atlas = Atlas.load(tmp_path / "atlas.json")
    before = Path(args.file)
    # A session the bridge really wrote, standing in for the one the car is
    # about to drive. The reading of it is the real code.
    driven = ROOT / "var" / "telemetry" / "ac-20261029-223927.csv"

    talks = []

    real_state = cli._conversation_state

    def _state(paths, args, spec, atlas, log_path, track_id):
        talk = real_state(paths, args, spec, atlas, log_path, track_id)
        talks.append(log_path)
        return talk

    monkeypatch.setattr(cli, "_conversation_state", _state)
    rig = _Rig(driven)
    monkeypatch.setattr(cli, "_rig_for", lambda args: rig)
    monkeypatch.setattr(
        cli, "_wait_for_the_session", lambda wait, paths, timeout_s, index: object()
    )

    from acautotune.ac.cars import read_car
    from acautotune.paths import discover

    spec = read_car(discover().install_root, "bmw_z4_gt3")

    talk = cli._conversation_state(paths, args, spec, atlas, before, "magione")
    fresh = cli._drive_and_measure_again(
        paths, args, spec, atlas, talk, "magione"
    )

    assert rig.restarts == 1
    assert fresh.log == driven
    assert talks[-1] == driven
