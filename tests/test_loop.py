"""Tests for the tuning loop's control flow, with the game stood in for.

The loop is the part of this program that has to be right and the part that
cannot be run here, because it needs a session. Four defects were found in it by
reading it in four passes; this file is how a fifth pass becomes unnecessary.

What is stood in for: the four calls that touch the game -- waiting for a
session, restarting it, driving the laps, and asking the app for a change. What
is real: everything else. The telemetry is a recorded session read by the real
reader, the measurement and diagnosis are the real code, the rule book is the
real book, the time layer prices against that real lap, the atlas is a real
atlas in a scratch file, and the report is the real report.

This file is marked slow: it measures a real session from a real log several
times over, and takes about two minutes.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.cli import RoundVerdict
from acautotune.diagnosis.atlas import Atlas
from acautotune.reference.rig import Rig
from acautotune.reference.session import DriveReport, PublicState

ROOT = Path(__file__).resolve().parents[1]
FULL_LOG = ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"
AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        not FULL_LOG.is_file()
        or not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
        reason="the recorded log or the game is not on this machine",
    ),
]


@pytest.fixture(scope="module")
def LOG(tmp_path_factory) -> Path:  # noqa: N802 - it is used as a fixture name
    """The recorded session cut to its first eight counted laps.

    A round reads the log once and a verification reads two more, so the whole
    session would make these tests slow. The columns and the values are the
    game's own; only the length is reduced.

    Eight laps and not fewer, because the evidence gate refuses to diagnose a
    car from fewer than four counted laps or from laps whose pace does not
    vary, and a cut of the first five has a pace variation of 0.79 per cent,
    below the one per cent the gate wants. The loop is what is being tested, so
    its input has to be a session it would actually act on.
    """
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    log = read_log(FULL_LOG)
    laps = analyse(log).valid_laps
    assert len(laps) >= 8, "the recorded log must hold eight laps for these tests"

    header = ",".join(log.columns)
    lines = [header]
    for row in range(laps[0].start_row, laps[7].end_row + 1):
        values = log.rows[row]
        lines.append(",".join("" if value is None else repr(value) for value in values))

    path = tmp_path_factory.mktemp("log") / "cut.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def _state(line) -> PublicState:
    """A car sitting on the racing line at the start of a lap.

    The position is the line's own first point, so the real distance check --
    which is what decides whether the session is on the track that was asked
    for -- runs against a car that is genuinely on it.
    """
    first = line.points[0]
    return PublicState(
        packet_id=1,
        steer=0.0,
        rpm=4000.0,
        spline_position=0.0,
        speed_kmh=120.0,
        velocity=(0.0, 0.0, 30.0),
        acc_g=(0.0, 0.0, 0.0),
        look=(0.0, 0.0, 1.0),
        up=(0.0, 1.0, 0.0),
        position=(first.x, first.y, first.z),
        car_damage=(0.0,),
        is_braking=False,
    )


class Fake:
    """A rig whose four calls hand back the recorded session."""

    def __init__(self, log: Path, laps: list[int] | None = None) -> None:
        self.log = log
        self.laps = [71532] if laps is None else laps
        self.restarts = 0
        self.drives = 0
        self.asks: list[tuple[str, float, int]] = []
        self.closed = False
        self.report = None
        self._line = None

    def on(self, line) -> Fake:
        """The racing line the stand-in car sits on."""
        self._line = line
        return self

    def rig(self) -> Rig:
        return Rig(
            wait=lambda timeout_s, hint: _state(self._line),
            restart=self._restart,
            drive=self._drive,
            ask=self._ask,
            close=self._close,
        )

    def _restart(self) -> None:
        self.restarts += 1

    def _drive(self, laps: int, folder: Path, previous):
        self.drives += 1
        self.report = DriveReport(laps=list(self.laps), log=self.log, connected=True)
        return self.report

    def _ask(self, parameter: str, value: float, request: int):
        self.asks.append((parameter, value, request))
        return {"result": "applied"}

    def _close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def _keep_the_real_files_out_of_it(no_real_state):
    """Keep the loop's writes out of the project's own files.

    The loop writes two things that outlive a round: the standing instruction,
    which belongs in `var/instruction.json`, and a setup file in the user's
    setups folder. A test that let either through would be editing the project's
    record and the driver's setups, which is the one thing a test must not do.
    The scratch files are made in `tests/conftest.py`, so every test that runs
    the loop is protected in the same way.
    """
    return no_real_state


@pytest.fixture
def line():
    """The racing line the stand-in car is placed on."""
    from acautotune.ac.tracks import read_track

    return read_track(AC_ROOT, "magione").ai_line


@pytest.fixture
def loop(tmp_path: Path, monkeypatch, line, LOG):
    """A rig and an atlas in a scratch file, so nothing real is touched.

    The telemetry folder is a scratch one too, holding the recorded log. The
    loop reads it to tell a session that already has laps in it from one the
    program has just started, and a test that let that question reach the
    driver's own folder would answer it from whatever stints happen to be on
    this machine.
    """
    folder = tmp_path / "telemetry"
    folder.mkdir(exist_ok=True)
    # Named the way the bridge names its logs, because the reader that counts
    # the laps of the session looks for files named like that and nothing else.
    (folder / f"ac-{LOG.name}").write_bytes(LOG.read_bytes())

    fake = Fake(LOG).on(line)
    monkeypatch.setattr(cli, "_rig", fake.rig())
    monkeypatch.setattr(cli, "_telemetry_folder", lambda: folder)
    monkeypatch.setattr(
        cli,
        "_atlas_path_for",
        lambda car_id, track_id: tmp_path / f"{car_id}__{track_id}.json",
    )
    fake.telemetry = folder
    return fake


def _args(**overrides) -> Namespace:
    values = {
        "car": "bmw_z4_gt3",
        "track": "magione",
        "layout": "",
        "laps": 8,
        "rounds": 2,
        "wait": 1.0,
        "apply": True,
        "car_index": 0,
        "install": None,
        "documents": None,
        "content_manager": None,
    }
    values.update(overrides)
    return Namespace(**values)


def test_a_run_records_the_baseline_and_then_one_change_per_round(
    loop, tmp_path: Path, capsys
) -> None:
    """Three rounds leave a baseline and at least the first round's change."""
    code = cli.cmd_tune(_args(rounds=3))

    atlas = Atlas.load(tmp_path / "bmw_z4_gt3__magione.json")
    assert code == 0
    assert len(atlas.baselines) == 1, "the car as it started is kept once"
    assert atlas.baselines[0].lap_time_s is not None
    assert atlas.baselines[0].laps > 0
    assert loop.drives == 3
    assert loop.restarts == 3, (
        "every round restarts: the telemetry folder already holds a session with "
        "laps in it, so the first round is measuring a session that was already "
        "there and has to replace it"
    )
    assert loop.closed is True


def test_a_session_that_was_already_running_is_restarted(
    loop, tmp_path: Path
) -> None:
    """The first round restarts a session that already has laps in it.

    Measured on this machine: a run that did not make this distinction
    inherited a four-lap session from the stint before it, and stopped with
    "the game counted 4 lap(s) and then nothing for 180 seconds" -- because
    the laps it waited for were never going to be driven.
    """
    assert (loop.telemetry / f"ac-{loop.log.name}").is_file()

    cli.cmd_tune(_args(rounds=1, laps=8))

    assert loop.restarts == 1


def test_a_session_the_program_has_just_started_is_not_restarted(
    loop, tmp_path: Path
) -> None:
    """A session with no laps in it is the one the program just started.

    The game refuses a restart while the car is still in its pit box waiting
    to be let out, and a refused restart leaves the round with the session it
    was supposed to replace. So a session with no laps is not restarted.
    """
    for log in loop.telemetry.glob("*.csv"):
        log.unlink()

    cli.cmd_tune(_args(rounds=1, laps=8))

    assert loop.restarts == 0


def test_the_baseline_is_recorded_from_the_first_round_only(loop, tmp_path: Path) -> None:
    cli.cmd_tune(_args(rounds=2))

    atlas = Atlas.load(tmp_path / "bmw_z4_gt3__magione.json")

    assert len(atlas.baselines) == 1


def test_a_round_with_no_lap_says_so_rather_than_crashing(
    tmp_path: Path, monkeypatch, capsys, line, LOG
) -> None:
    """The likeliest first failure: the session ran and no lap was counted."""
    fake = Fake(LOG, laps=[]).on(line)
    monkeypatch.setattr(cli, "_rig", fake.rig())
    monkeypatch.setattr(
        cli,
        "_atlas_path_for",
        lambda car_id, track_id: tmp_path / "atlas.json",
    )

    code = cli.cmd_tune(_args(rounds=1))

    printed = capsys.readouterr().out
    assert code == 1
    assert "finished no lap" in printed
    assert "min()" not in printed
    assert not Atlas.load(tmp_path / "atlas.json").baselines, (
        "a round that drove nothing is not a baseline"
    )


def test_every_ending_reaches_the_report(loop, tmp_path: Path, capsys) -> None:
    """Whatever ends the loop, the driver is told what the fastest setup was.

    A one-round run is the shortest ending: the loop measures, plans, and stops
    because it was asked for one round.
    """
    code = cli.cmd_tune(_args(rounds=1))

    printed = capsys.readouterr().out
    assert code == 0
    assert "the fastest setup" in printed


def test_the_change_is_asked_for_in_the_running_session(loop, capsys) -> None:
    cli.cmd_tune(_args(rounds=2))

    printed = capsys.readouterr().out
    assert loop.asks, "the app in the game is asked to make the change"
    assert "the app says:" in printed


def test_without_apply_the_driver_is_told_to_load_it(loop, capsys) -> None:
    code = cli.cmd_tune(_args(rounds=2, apply=False))

    printed = capsys.readouterr().out
    assert code == 0
    assert "load that setup in the game" in printed
    assert not loop.asks, "nothing is asked of the game when the file is not written"
    # and the report still comes, because something was measured
    assert "the fastest setup" in printed


def test_the_session_is_let_go_even_when_the_loop_ends(loop) -> None:
    cli.cmd_tune(_args(rounds=1))

    assert loop.closed is True


def _verdict(**overrides) -> RoundVerdict:
    """A verification of the round before, with the numbers given.

    The check itself reads two sessions and is tested on the real recordings in
    `tests/test_round_recording.py`. What is being tested here is what the loop
    does with the answer, so the answer is supplied.
    """
    values = {
        "verdict": "confirmed",
        "lap_time_before_s": 71.000,
        "lap_time_after_s": 71.400,
        "scatter_s": 0.067,
    }
    values.update(overrides)
    return RoundVerdict(**values)


def test_a_change_that_cost_time_is_taken_back_out(
    loop, monkeypatch, capsys, no_real_state
) -> None:
    """A change that lost time is not left in the car for the next round.

    The atlas refuses that direction again, which stops the search repeating it,
    but a refusal leaves the loss fitted: the next round would diagnose a car
    worse than the one before it and build its change on top of the loss.
    """
    from acautotune.ac.setups import read_setup

    documents = no_real_state
    game_file = documents / "setups" / "bmw_z4_gt3" / "generic" / "last.ini"
    before_the_run = read_setup(game_file)

    monkeypatch.setattr(cli, "_verify_round", lambda *a, **k: _verdict())

    code = cli.cmd_tune(_args(rounds=2))

    printed = capsys.readouterr().out
    assert code == 0
    assert "the change comes back out" in printed
    assert "-revert-" in printed, "the file that puts it back is named"

    prescribed, taken_back = loop.asks[0], loop.asks[-1]
    assert taken_back[0] == prescribed[0], "the same adjustment comes back out"
    assert taken_back[1] != prescribed[1], "it is put back, not set again"
    assert taken_back[2] == 0, "a revert is not a prescription, so it is request zero"

    # Both routes carry the revert, or the car and the file disagree.
    reverted = read_setup(
        documents
        / "setups"
        / "bmw_z4_gt3"
        / "magione"
        / f"autotune-bmw_z4_gt3-revert-{taken_back[0].lower()}-back-to-{taken_back[1]:g}.ini"
    )
    assert taken_back[1] == pytest.approx(before_the_run.values[taken_back[0]])
    assert reverted.values[taken_back[0]] == pytest.approx(
        before_the_run.values[taken_back[0]]
    )
    fitted = read_setup(game_file)
    # Every value, not only the adjustment named: a rule that moves both corners
    # of an axle is one prescription, and putting back one of them would leave
    # the car asymmetric.
    assert fitted.values == before_the_run.values, (
        "the file the game keeps is put back as it was"
    )


def test_a_revert_takes_the_instruction_back_with_it(
    loop, monkeypatch, capsys, no_real_state
) -> None:
    """The contract asked for the change, so it goes when the change goes."""
    from acautotune.diagnosis import instruction as instruction_module

    monkeypatch.setattr(cli, "_verify_round", lambda *a, **k: _verdict())

    cli.cmd_tune(_args(rounds=2))

    printed = capsys.readouterr().out
    assert "is retracted" in printed
    assert not instruction_module.DEFAULT_PATH.exists(), (
        "an instruction that asked for a change the car no longer has would go on "
        "asking for it"
    )


def test_a_loss_inside_the_scatter_leaves_the_change_fitted(
    loop, monkeypatch, capsys, no_real_state
) -> None:
    """A difference the driving could have made is not a loss."""
    monkeypatch.setattr(
        cli,
        "_verify_round",
        lambda *a, **k: _verdict(lap_time_after_s=71.030),
    )

    cli.cmd_tune(_args(rounds=2))

    printed = capsys.readouterr().out
    assert "the change comes back out" not in printed
    assert not [
        path
        for path in (no_real_state / "setups" / "bmw_z4_gt3" / "magione").glob("*.ini")
        if "-revert-" in path.name
    ], "nothing is written when the loss is the driving"
    assert not [ask for ask in loop.asks if ask[2] == 0], "and nothing is asked of it"
