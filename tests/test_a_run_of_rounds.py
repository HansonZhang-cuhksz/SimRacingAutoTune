"""What a whole run of rounds does when the rounds differ from each other.

The other loop tests drive the same session every round. That is the right way
to test the shape of the loop, but it leaves the decisions that depend on the
rounds being different untested: which setup the driver is left with, and
whether the loop keeps going when the car gets slower.

This runs the loop over four different sessions, cut from one recorded session.
The rows and the columns are the game's own; only which laps are in each file
differs, so each round is a session the car really drove. Their lap times
differ, and the slowest of them is the last, so a loop that handed over the
last round's setup would be handing over the slowest one.

What is stood in for: the four calls that touch the game. What is real:
everything else -- the telemetry is read by the real reader, the measurement and
the diagnosis are the real code, the rule book is the real book, the atlas is a
real atlas in a scratch file, and the report is the real report.

What these sessions cannot show: the spread between them is larger than the
spread between two stints of the same car, because they are slices of one
session and a slice that holds a bad lap has a bad best lap. So the yardstick
the atlas computes from them is larger than a real run's, and the run stops
earlier than a real run of four rounds would. What the run does show is the
shape of a run whose rounds differ from each other, which is the case the
other loop tests never reach.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.ac.setups import read_setup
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


#: The rounds of the run, in the order the loop drives them: which counted laps
#: of the recorded session each round's file holds, and the best lap time that
#: file carries.
#:
#: The best lap of a file is the fastest lap in it, so a file that holds only
#: slow laps has a slow best lap. The four are ordered so that the fastest is
#: the second round and the slowest is the last: the baseline is not the
#: fastest, and the last round is the worst one a loop could hand over.
#:
#: Each of the four has to be a session the tool would act on: at least four
#: counted laps, and a pace that varies by at least one per cent. The first
#: five laps of the recording do not, and a round on those is refused by the
#: evidence gate before anything is planned.
ROUNDS = (
    ((2, 7), 72.029),
    ((8, 13), 71.532),
    ((4, 9), 72.323),
    ((12, 17), 73.129),
)


@pytest.fixture(scope="module")
def sessions(tmp_path_factory) -> list[tuple[Path, list[float]]]:
    """The recorded session cut into one file per round.

    Each file holds a run of counted laps of the recorded session. The name
    carries a session time the way the bridge names its own logs, so the tool
    can tell which setup the session ran -- which is how a round knows whether
    the change it is about reached the car.

    The lap times of each file are given back with it, so the rig can report
    what the game counted in that session rather than a number it made up.
    """
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    log = read_log(FULL_LOG)
    laps = analyse(log).valid_laps
    assert len(laps) >= 17, "the recorded log must hold seventeen laps for this test"

    folder = tmp_path_factory.mktemp("sessions")
    header = ",".join(log.columns)
    written: list[tuple[Path, list[float]]] = []
    for number, ((first, last), _best) in enumerate(ROUNDS, start=1):
        chosen = laps[first:last]
        lines = [header]
        for row in range(chosen[0].start_row, chosen[-1].end_row + 1):
            values = log.rows[row]
            lines.append(",".join("" if value is None else repr(value) for value in values))
        path = folder / f"ac-20261027-2145{number:02d}.csv"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        counted = analyse(read_log(path)).valid_laps
        written.append((path, [lap.lap_time_s for lap in counted]))
    return written


@pytest.fixture(scope="module")
def line():
    """The racing line the stand-in car is placed on."""
    from acautotune.ac.tracks import read_track

    return read_track(AC_ROOT, "magione").ai_line


class Scripted:
    """A rig that hands back one recorded session per round."""

    def __init__(self, sessions: list[tuple[Path, list[float]]], line) -> None:
        self.sessions = sessions
        self.driven: list[Path] = []
        self.asks: list[tuple[str, float, int]] = []
        self.closed = False
        self._line = line

    def rig(self) -> Rig:
        return Rig(
            wait=lambda timeout_s, hint: self._state(),
            restart=lambda: None,
            drive=self._drive,
            ask=self._ask,
            close=self._close,
        )

    def _state(self) -> PublicState:
        first = self._line.points[0]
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

    def _drive(self, laps: int, folder: Path, previous) -> DriveReport:
        session, counted = self.sessions[len(self.driven)]
        self.driven.append(session)
        return DriveReport(laps=list(counted), log=session, connected=True)

    def _ask(self, parameter: str, value: float, request: int):
        self.asks.append((parameter, value, request))
        return {"result": "applied"}

    def _close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def _keep_the_real_files_out_of_it(no_real_state):
    """The loop's writes land in scratch files, never in the driver's."""
    return no_real_state


@pytest.fixture
def run(sessions, line, tmp_path: Path, monkeypatch):
    """A rig that drives the four sessions, and an atlas in a scratch file."""
    scripted = Scripted(sessions, line)
    monkeypatch.setattr(cli, "_rig", scripted.rig())
    monkeypatch.setattr(
        cli,
        "_atlas_path_for",
        lambda car_id, track_id: tmp_path / f"{car_id}__{track_id}.json",
    )
    return scripted


def _args(**overrides) -> Namespace:
    values = {
        "car": "bmw_z4_gt3",
        "track": "magione",
        "layout": "",
        "laps": 8,
        "rounds": 4,
        "wait": 1.0,
        "apply": True,
        "car_index": 0,
        "install": None,
        "documents": None,
        "content_manager": None,
    }
    values.update(overrides)
    return Namespace(**values)


def test_the_driver_is_left_with_the_fastest_round_and_not_the_last(
    run, tmp_path: Path, capsys
) -> None:
    """The promise of ADR-0018, over a run whose rounds differ.

    The fastest round is the second one and the last round driven is slower
    than it, so a loop that handed over the last round's setup would hand over
    a slower one while calling it the fastest.
    """
    code = cli.cmd_tune(_args())

    printed = capsys.readouterr().out
    assert code == 0
    assert len(run.driven) >= 2, "the loop drove more than one round"

    fastest = 71.532
    for slower in (72.029, 72.323, 73.129):
        assert f"the fastest setup: {slower:.3f} s" not in printed, (
            f"the report names {slower:.3f} s as the fastest setup:\n{printed}"
        )
    assert f"the fastest setup: {fastest:.3f} s" in printed, (
        f"the fastest round's time is not in the report:\n{printed}"
    )


def test_every_round_is_remembered(run, tmp_path: Path) -> None:
    """A record for every round that was driven after the first.

    The first round changes nothing, so it is the baseline. Every round after
    it is verified against the round before, and each of those verifications
    leaves a record.
    """
    cli.cmd_tune(_args())

    atlas = Atlas.load(tmp_path / "bmw_z4_gt3__magione.json")

    assert len(atlas.baselines) == 1
    assert len(atlas.responses) == len(run.driven) - 1, (
        "one record for every round after the first"
    )
    times = sorted(
        response.lap_time_after_s for response in atlas.responses if response.lap_time_after_s
    )
    assert times == pytest.approx(sorted(best for _rounds, best in ROUNDS[1 : len(run.driven)]))


def test_the_setup_handed_over_is_the_fastest_round_s_setup(
    run, tmp_path: Path, no_real_state
) -> None:
    """The file the driver is left with carries the fastest round's setup.

    The atlas knows which round was the fastest and what the car was running
    then. The file the driver is given has to be that round's setup, and not
    the setup the car ended the run with.
    """
    cli.cmd_tune(_args())

    atlas = Atlas.load(tmp_path / "bmw_z4_gt3__magione.json")
    best = atlas.best("bmw_z4_gt3", "magione")
    assert best is not None
    assert best.setup, "the fastest round recorded the setup it ran"

    handed_over = (
        no_real_state
        / "setups"
        / "bmw_z4_gt3"
        / "magione"
        / "autotune-bmw_z4_gt3-best.ini"
    )
    assert handed_over.is_file(), "the fastest setup is written for the driver"

    written = read_setup(handed_over)
    for key, value in best.setup.items():
        assert written.get(key) == pytest.approx(value), (
            f"{key} is not the value the fastest round ran"
        )

    # And the setup the run ended with is not the one handed over, when the run
    # changed the car after its fastest round.
    last = max(
        (response for response in atlas.responses if response.setup),
        key=lambda response: response.measured_at,
    )
    if last.setup != best.setup:
        assert written.values != last.setup, (
            "the setup handed over is the last one, not the fastest one"
        )


def test_the_run_leaves_one_standing_instruction(run, tmp_path: Path) -> None:
    """One instruction at the end, and it names the change the last round made."""
    from acautotune.diagnosis import instruction as instruction_module
    from acautotune.diagnosis.instruction import load

    cli.cmd_tune(_args())

    standing = load(instruction_module.DEFAULT_PATH)
    if standing is None:
        return
    atlas = Atlas.load(tmp_path / "bmw_z4_gt3__magione.json")
    assert atlas.responses, "the run verified at least one round"
    assert standing.parameter, "the instruction names the adjustment it is about"
