"""The automatic tuning run, and the driver in conversation with the agent.

What is stood in for: the model (a scripted client that answers with set tool
calls), the network (nothing here reaches it), and the game (a rig whose four
calls answer from what the test gives it, with the stints cut from a recorded
session). What is real: the tunnel's validation and its one-change gate, the
run's control of when a stint happens, the measurement of each stint by the
real reader and diagnosis, and the setup file the run leaves behind.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path

import pytest

from acautotune.ac.setups import read_setup
from acautotune.agent.autotune import AutotuneError, autotune
from acautotune.agent.client import ChatReply, EveryModelTimedOut, ToolCall
from acautotune.agent.conversation import TURNS_PER_MESSAGE, Conversation
from acautotune.agent.tools import Toolkit
from acautotune.reference.session import DriveReport

ROOT = Path(__file__).resolve().parents[1]
AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
FULL_LOG = ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"
HAS_Z4 = (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir()

pytestmark = [
    pytest.mark.skipif(
        not HAS_Z4 or not FULL_LOG.is_file(),
        reason="the recorded log or the game is not on this machine",
    )
]


@functools.lru_cache(maxsize=1)
def _recorded_session():
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    log = read_log(FULL_LOG)
    return log, analyse(log).valid_laps


@functools.lru_cache(maxsize=32)
def _slice_text(first: int, last: int) -> str:
    log, laps = _recorded_session()
    chosen = laps[first:last]
    lines = [",".join(log.columns)]
    for row in range(chosen[0].start_row, chosen[-1].end_row + 1):
        values = log.rows[row]
        lines.append(",".join("" if value is None else repr(value) for value in values))
    return "\n".join(lines) + "\n"


def _stint_files(folder: Path, count: int) -> list[Path]:
    """`count` sessions cut from the recorded one, each a run of counted laps.

    They are written into `folder`, which the fixture keeps a level below the
    telemetry folder: the tool falls back to the newest log beside the folder
    when a drive reports none, and a stint that reports none has to be a
    stint with no log rather than one that found another.

    The windows are the fast part of the session first and the slow part
    last, so a rig that hands them back in order hands back stints whose lap
    times differ the way two stints of one car differ -- which is what the
    incumbent rule has to be tested against.
    """
    folder.mkdir(parents=True, exist_ok=True)
    windows = [(2, 8), (4, 10), (12, 17), (8, 14), (6, 12), (10, 16)]
    written = []
    for number in range(count):
        first, last = windows[number % len(windows)]
        path = folder / f"ac-20261101-1200{number:02d}.csv"
        path.write_text(_slice_text(first, last), encoding="utf-8", newline="\n")
        written.append(path)
    return written


class ScriptedRig:
    """The game stood in for: each stint hands back the next recorded session."""

    def __init__(self, logs: list[Path]) -> None:
        self._logs = list(logs)
        self.asks: list[tuple[str, float, int]] = []
        self.drives = 0
        self.restarts = 0
        self.waited = 0

    def wait(self, timeout_s: float, hint: str = "") -> object:
        self.waited += 1
        return object()

    def restart(self) -> None:
        self.restarts += 1

    def drive(self, laps: int, folder: Path, previous, restart_expected: bool = True):
        log = self._logs[min(self.drives, len(self._logs) - 1)]
        self.drives += 1
        return DriveReport(laps=list(range(laps)), log=log, connected=True)

    def ask(self, key: str, value: float, request: int) -> dict:
        self.asks.append((key, value, request))
        return {"result": "applied", "request": request}

    def close(self) -> None:
        pass


class ScriptedModel:
    """The model stood in for: answers the replies it was given."""

    def __init__(self, replies: list) -> None:
        self.replies = list(replies)
        self.seen: list[list[dict]] = []

    def complete(self, messages, tools=None):
        self.seen.append([dict(message) for message in messages])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _call(name: str, arguments: dict, call_id: str = "call_1") -> ChatReply:
    raw = [
        {
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }
    ]
    return ChatReply(
        model="scripted",
        message={"role": "assistant", "content": "", "tool_calls": raw},
        text="",
        tool_calls=(ToolCall(id=call_id, name=name, arguments=arguments),),
    )


def _say(text: str) -> ChatReply:
    return ChatReply(model="scripted", message={"role": "assistant", "content": text}, text=text)


def _a_setup_the_car_stands_in(spec, folder: Path) -> Path:
    """A saved setup for the car, at the low end of each declared range.

    The run builds the setup it leaves behind from the setup the car stands
    in, so the test gives the car one: the values are legal in each
    parameter's own declared representation, taken from the car rather than
    written down here.
    """
    from acautotune.ac.setups import SetupValues, write_setup

    values = {}
    for key in spec.parameter_keys:
        parameter = spec.parameter(key)
        values[key] = 0.0 if parameter.stores_click_index else parameter.minimum
    path = folder / "setups" / "bmw_z4_gt3" / "generic" / "last.ini"
    write_setup(path, SetupValues(values=values))
    return path


@pytest.fixture
def session(tmp_path, monkeypatch):
    """The real Z4's declarations, a scratch documents folder, and no real logs.

    The telemetry folder is pointed at the scratch directory: the tool falls
    back to the newest log on disk when a drive reports none, and a test left
    looking at the project's own `var/telemetry` would measure a session the
    owner recorded instead of the one it set up.
    """
    from acautotune.ac.cars import read_car
    from acautotune.agent import tools as tools_module
    from acautotune.paths import AcPaths

    spec = read_car(AC_ROOT, "bmw_z4_gt3")
    paths = AcPaths(install_root=AC_ROOT, documents_root=tmp_path)
    logs_folder = tmp_path / "telemetry"
    logs_folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(tools_module, "_telemetry_folder", lambda: logs_folder)

    _a_setup_the_car_stands_in(spec, tmp_path)
    logs = _stint_files(logs_folder / "sessions", 8)
    return spec, paths, ScriptedRig(logs)


def _toolkit(session) -> Toolkit:
    import httpx

    spec, paths, rig = session
    return Toolkit(
        paths=paths,
        car_id="bmw_z4_gt3",
        track_id="magione",
        rig=rig,
        spec=spec,
        laps=6,
        http=httpx.Client(
            transport=httpx.MockTransport(lambda _request: httpx.Response(200, text="")),
            timeout=5.0,
        ),
    )


# -- the automatic run ------------------------------------------------------


def test_the_program_drives_and_the_model_prescribes(session, tmp_path) -> None:
    """One change per stint, each measured, and a setup written at the end.

    The model is asked to change the pressure before the first stint, and it
    reports at the end. Everything between is the program's own work.
    """
    toolkit = _toolkit(session)
    spec, paths, rig = session
    model = ScriptedModel(
        [
            _call("get_current_setup", {}),
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("the report: one change, measured"),
        ]
    )
    events: list[tuple[str, dict]] = []

    result = autotune(
        toolkit,
        model,
        stints=2,
        transcript_path=tmp_path / "agent.json",
        on_event=lambda name, payload: events.append((name, payload)),
    )

    # Baseline, then the stint that measures the change: two drives, and no
    # restart -- the session carries on and the stint measures its own laps.
    assert rig.drives == 2
    assert rig.restarts == 0
    assert result.stints == 2
    assert result.report.startswith("the report")
    assert [change["key"] for change in result.changes] == ["PRESSURE_LF"]
    assert result.setup_path.is_file()
    # The file is the setup of the stint the run hands over: the one that
    # tested fastest, which is the baseline when the change cost time.
    incumbent = result.records[result.incumbent - 1]
    assert read_setup(result.setup_path).values == incumbent.values
    assert incumbent.values["PRESSURE_LF"] in {24.0, result.records[0].values["PRESSURE_LF"]}

    kinds = [name for name, _ in events]
    assert kinds.count("stint") == 2
    assert kinds.count("change") == 1
    assert kinds.count("verdict") == 1
    # The measurement reached the model: the last message it saw carries the
    # stint's numbers rather than a request to drive again.
    last = model.seen[-1][-1]["content"]
    assert "best_lap_s" in last or "stint budget" in last


def test_a_change_that_was_never_measured_is_not_in_the_final_setup(session, tmp_path) -> None:
    """What the model changes after the last measurement is not kept.

    A change the run has no stint left to measure would sit in the car
    unmeasured; the setup the run writes must not carry it, and the model is
    told the budget is spent rather than being obeyed.
    """
    toolkit = _toolkit(session)
    spec, paths, rig = session
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            # The budget is spent: this one must not land.
            _call("set_parameter", {"key": "PRESSURE_RF", "value": 26.0}),
            _say("done"),
        ]
    )
    result = autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    assert [change["key"] for change in result.changes] == ["PRESSURE_LF"]
    # The change was asked for once; nothing else was asked of the game after
    # the budget ran out, so the unmeasured value never reached the car.
    assert rig.asks[0] == ("PRESSURE_LF", 24.0, 1)
    assert ("PRESSURE_RF", 26.0) not in [(key, value) for key, value, _ in rig.asks]
    written = read_setup(result.setup_path)
    assert written.get("PRESSURE_RF") != 26.0


def test_an_illegal_change_does_not_cost_a_stint(session, tmp_path) -> None:
    """A refused value is answered, and the model gets another turn to try."""
    toolkit = _toolkit(session)
    spec, paths, rig = session
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 999.0}),
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("done"),
        ]
    )
    result = autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    # The illegal value cost a turn, not the stint: the measurement still ran
    # and the change that landed is the legal one.
    assert result.stints == 2
    assert [change["after"] for change in result.changes] == [24.0]
    assert rig.asks[0] == ("PRESSURE_LF", 24.0, 1)
    assert 999.0 not in [value for _key, value, _request in rig.asks]


def test_a_slower_change_is_put_back_and_not_handed_over(session, tmp_path) -> None:
    """The run hands over the best setup it measured, not the last it tried.

    The baseline is a fast slice of the session, the stint after the change a
    slow one. The change is put back in the car, the file the run writes is
    the baseline's, and the model is told which stint is the best so far.
    """
    toolkit = _toolkit(session)
    spec, paths, rig = session
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("the pressure change cost more than it was worth"),
        ]
    )
    events: list[tuple[str, dict]] = []

    result = autotune(
        toolkit,
        model,
        stints=2,
        transcript_path=tmp_path / "a.json",
        on_event=lambda name, payload: events.append((name, payload)),
    )

    baseline_best = result.records[0].best_lap_s
    changed_best = result.records[1].best_lap_s
    assert baseline_best is not None and changed_best is not None
    assert baseline_best < changed_best, "the fixture must make the change slower"

    # The car is left in the baseline setup: the file says so, and the change
    # was put back through the channel.
    assert result.incumbent == 1
    written = read_setup(result.setup_path)
    baseline_value = result.records[0].values["PRESSURE_LF"]
    assert written.get("PRESSURE_LF") == baseline_value
    assert written.get("PRESSURE_LF") != 24.0
    assert rig.asks[-1] == ("PRESSURE_LF", baseline_value, 2)

    # And the model saw the judgment and the best stint, so its next change
    # is made against a setup that was measured.
    seen = "\n".join(str(message.get("content")) for message in model.seen[-1])
    assert '"kept": false' in seen
    assert "best setup measured so far is stint 1" in seen
    assert [name for name, _ in events].count("verdict") == 1


def test_a_faster_change_is_the_setup_handed_over(session, tmp_path) -> None:
    """A change the stint supports is the one written out, and no restore."""
    toolkit = _toolkit(session)
    spec, paths, rig = session
    # The recorded windows are slow last, so the second stint here is the
    # faster slice of the session and the change it measures stands.
    logs = _stint_files(tmp_path / "telemetry" / "sessions", 8)
    slow = next(path for path in logs if path.name.endswith("02.csv"))
    fast = next(path for path in logs if path.name.endswith("00.csv"))
    rig._logs = [slow, fast]
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("the pressure change helped"),
        ]
    )

    result = autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    assert result.records[0].best_lap_s > result.records[1].best_lap_s
    assert result.incumbent == 2
    assert read_setup(result.setup_path).get("PRESSURE_LF") == 24.0
    # Only the change itself was asked for; nothing was put back.
    assert len(rig.asks) == 1


def test_a_stint_measurement_reports_dynamics_and_the_rule_book(session) -> None:
    """The measurement handed to the model carries the car's dynamic state and
    the causal rule book's prescription, not only the lap times."""
    toolkit = _toolkit(session)
    toolkit.take_the_session()
    try:
        out = toolkit.run_stint(laps=6)
    finally:
        toolkit.close()

    dynamics = out["dynamics"]
    assert dynamics["understeer_ratio"] is not None
    assert dynamics["entry_understeer_ratio"] is not None
    assert dynamics["midcorner_understeer_ratio"] is not None
    assert dynamics["exit_understeer_ratio"] is not None
    assert dynamics["front_roll_share"] is not None
    assert dynamics["rear_roll_share"] is not None
    assert dynamics["braking_front_share"] is not None
    assert dynamics["power_rear_slip"] is not None
    assert dynamics["min_ride_height_front_mm"] is not None
    assert dynamics["mean_rake_mm"] is not None
    assert "dampers" in dynamics
    assert "corners" in dynamics and len(dynamics["corners"]) > 0
    assert "rule_book" in out
    assert out["rule_book"]["rule_id"]
    assert out["rule_book"]["mechanism"]
    assert out["rule_book"]["falsifier"]


def test_a_change_that_cured_the_symptom_is_kept_despite_a_slower_lap(
    session, tmp_path
) -> None:
    """When a change cures the car's diagnosed entry understeer as predicted,
    it is kept even though the second stint's mean lap time is slower."""
    from acautotune.ac.setups import SetupValues, write_setup

    toolkit = _toolkit(session)
    spec, paths, rig = session
    # Start ARB_FRONT at click 2 so softening it to click 1 tests the
    # entry-understeer mechanical rule (`entry_understeer_ratio falls`).
    saved_path = paths.setups_root / "bmw_z4_gt3" / "generic" / "last.ini"
    saved = dict(read_setup(saved_path).values)
    saved["ARB_FRONT"] = 2.0
    write_setup(saved_path, SetupValues(values=saved))

    logs = _stint_files(tmp_path / "telemetry" / "sessions", 8)
    understeering_fast = next(path for path in logs if path.name.endswith("04.csv"))
    balanced_slow = next(path for path in logs if path.name.endswith("02.csv"))
    rig._logs = [understeering_fast, balanced_slow]
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "ARB_FRONT", "value": 1.0}),
            _say("the softer front bar cured the entry understeer"),
        ]
    )

    result = autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    assert result.records[0].mean_s < result.records[1].mean_s
    check = result.records[1].behavior_check
    assert check is not None
    assert check["verdict"] in {"confirmed", "partly confirmed"}
    assert result.incumbent == 2
    assert read_setup(result.setup_path).get("ARB_FRONT") == 1.0
    assert len(rig.asks) == 1


def test_a_change_whose_dynamic_prediction_was_falsified_is_put_back_despite_a_faster_lap(
    session, tmp_path
) -> None:
    """A change that worsened the car's diagnosed understeer is refused and
    restored even when the stint's lap time was faster."""
    toolkit = _toolkit(session)
    spec, paths, rig = session

    def write_slice(name: str, first: int, last: int) -> Path:
        out = tmp_path / "telemetry" / "sessions" / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(_slice_text(first, last), encoding="utf-8", newline="\n")
        return out

    # Slice 1 (`laps[12:17]`) has milder understeer and a slower mean lap time;
    # slice 2 (`laps[0:6]`) has a faster mean lap time and significantly worse
    # understeer, falsifying the prediction that understeer falls.
    milder_slow = write_slice("ac-20261101-140001.csv", 12, 17)
    worse_fast = write_slice("ac-20261101-140002.csv", 0, 6)
    rig._logs = [milder_slow, worse_fast]
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("the understeer worsened so the change was put back"),
        ]
    )

    result = autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    assert result.records[1].mean_s < result.records[0].mean_s
    check = result.records[1].behavior_check
    assert check is not None
    assert check["verdict"] == "falsified"
    assert result.incumbent == 1
    baseline_value = result.records[0].values["PRESSURE_LF"]
    assert read_setup(result.setup_path).get("PRESSURE_LF") == baseline_value
    assert rig.asks[-1] == ("PRESSURE_LF", baseline_value, 2)


def test_the_run_writes_what_it_measured(session, tmp_path) -> None:
    """The stints, the verdicts and the setup of each one, on disk."""
    toolkit = _toolkit(session)
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("done"),
        ]
    )
    evidence = tmp_path / "evidence.json"
    result = autotune(
        toolkit,
        model,
        stints=2,
        transcript_path=tmp_path / "a.json",
        evidence_path=evidence,
    )

    written = json.loads(evidence.read_text(encoding="utf-8"))
    assert written["incumbent"] == result.incumbent
    assert len(written["stints"]) == 2
    assert written["stints"][1]["change"]["key"] == "PRESSURE_LF"
    assert written["stints"][0]["values"]["PRESSURE_LF"] != 24.0
    assert written["report"] == "done"


def test_a_change_is_measured_by_the_laps_that_began_after_it(session, tmp_path) -> None:
    """The lap in progress when the change lands is a lap of both setups.

    The log grows while the stint drives, as it does in the game: the first
    half is written before the change and the second half after it. What the
    stint measures is the second half, and the lap that straddles the change
    is left out.
    """
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    toolkit = _toolkit(session)
    spec, paths, rig = session
    log = read_log(FULL_LOG)
    laps = analyse(log).valid_laps
    chosen = laps[2:8]
    header = ",".join(log.columns)

    def rows_of(first: int, last: int) -> list[str]:
        lines = []
        for row in range(chosen[first].start_row, chosen[last].end_row + 1):
            values = log.rows[row]
            lines.append(
                ",".join("" if value is None else repr(value) for value in values)
            )
        return lines

    live = tmp_path / "telemetry" / "ac-20261101-130000.csv"
    live.parent.mkdir(parents=True, exist_ok=True)
    live.write_text(
        "\n".join([header, *rows_of(0, 2)]) + "\n", encoding="utf-8", newline="\n"
    )

    # The change lands here, with three laps already in the log.
    assert "changed" in toolkit.set_parameter("PRESSURE_LF", 24.0)
    mark = toolkit._from_row
    assert mark > 0

    # The stint drives on: the rest of the laps are written.
    with live.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(rows_of(3, 5)) + "\n")

    measured = toolkit._measure(live)
    # The three laps before the change are not measured, and the lap that
    # straddles the change is not either.
    assert measured["counted_laps"] <= 2
    assert measured["counted_laps"] >= 1


def test_a_turn_that_changed_nothing_is_told_to_change_something(session, tmp_path) -> None:
    """The program says what it needs from the model, turn by turn.

    Measured on this machine: a model read the web for eight turns and never
    made a change, and the stint it was holding went by undriven. So a turn
    that changes nothing is answered with what is left and what is wanted.
    """
    toolkit = _toolkit(session)
    spec, paths, rig = session
    model = ScriptedModel([_call("web_search", {"query": "tyre pressure"})] * 12)

    with pytest.raises(AutotuneError, match="no legal change"):
        autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    said = "\n".join(str(message.get("content")) for message in model.seen[-1])
    assert "did not change the car" in said
    assert "set_parameter" in said
    assert "turns left" in said


def test_the_run_tells_the_model_that_it_does_not_drive(session, tmp_path) -> None:
    """The model's instructions match what the program does.

    The base prompt tells the model to take a baseline stint, because in a
    free run it is the model that drives. In an automatic run the program has
    driven it and taken the driving tools away -- so the run says so, or the
    model spends its turns looking for a way to measure a car that has been
    measured for it.
    """
    toolkit = _toolkit(session)
    spec, paths, rig = session
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("the report"),
        ]
    )

    autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    system = model.seen[0][0]["content"]
    assert "You do not drive" in system
    assert "baseline stint has already been driven" in system


def test_the_model_cannot_drive_its_own_stint_in_the_automatic_run(
    session, tmp_path
) -> None:
    """The program drives; a stint the model drove would spend two for one.

    The tool is refused rather than obeyed, so the model learns the run's
    shape instead of driving a stint nothing prescribed for.
    """
    toolkit = _toolkit(session)
    spec, paths, rig = session
    model = ScriptedModel(
        [
            _call("run_stint", {}),
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("done"),
        ]
    )
    result = autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    # The baseline and the stint that measured the change: no third drive.
    assert rig.drives == 2
    assert result.stints == 2
    # And the tool is not offered to it either.
    offered = [tool["function"]["name"] for tool in toolkit.schemas()]
    assert "run_stint" not in offered
    assert "launch_session" not in offered
    assert "set_parameter" in offered


def test_a_run_with_no_legal_change_stops_with_its_reason(session, tmp_path) -> None:
    """A model that only reads the car is stopped, not driven on unchanged."""
    from acautotune.agent.autotune import TURNS_PER_STINT

    toolkit = _toolkit(session)
    model = ScriptedModel(
        [_call("list_parameters", {})] * TURNS_PER_STINT * 2
    )
    with pytest.raises(AutotuneError, match="no legal change"):
        autotune(toolkit, model, stints=3, transcript_path=tmp_path / "a.json")


def test_a_stint_that_cannot_be_measured_stops_the_run(session, tmp_path) -> None:
    """A stint with no log is a run with no measurement, and it says so."""
    toolkit = _toolkit(session)
    session[2].drive = lambda laps, folder, previous, restart_expected=True: DriveReport(
        laps=[], log=None
    )
    model = ScriptedModel([_call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0})])
    with pytest.raises(AutotuneError, match="could not be measured"):
        autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")


def test_a_session_that_does_not_open_stops_before_any_drive(session, tmp_path) -> None:
    """The run says the session did not open rather than driving nothing."""
    from acautotune.reference.session import DriveError

    toolkit = _toolkit(session)

    def no_session(index: int, timeout_s: float) -> object:
        raise DriveError("the game did not start a session")

    toolkit.rig.wait = no_session
    model = ScriptedModel([])
    with pytest.raises(AutotuneError, match="did not start a session"):
        autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")
    assert toolkit.rig.drives == 0


def test_a_timed_out_chain_stops_the_automatic_run(session, tmp_path) -> None:
    toolkit = _toolkit(session)
    model = ScriptedModel([EveryModelTimedOut("every model timed out")])
    with pytest.raises(EveryModelTimedOut):
        autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")


def test_the_run_refuses_a_budget_with_no_room_for_a_change(session, tmp_path) -> None:
    toolkit = _toolkit(session)
    with pytest.raises(AutotuneError, match="at least one stint"):
        autotune(toolkit, ScriptedModel([]), stints=0)


# -- the conversation -------------------------------------------------------


def test_the_conversation_remembers_what_it_did(session, tmp_path) -> None:
    """A second message is answered with the first exchange in the history."""
    toolkit = _toolkit(session)
    model = ScriptedModel(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _say("the left front is now at 24 psi"),
            _say("it is still the left front at 24 psi, as I set it"),
        ]
    )
    talk = Conversation(toolkit, model, tmp_path / "chat.json")

    first = talk.say("set the left front pressure to 24")
    second = talk.say("what did you do?")

    assert first.startswith("the left front")
    assert second.startswith("it is still")
    history = model.seen[-1]
    assert any(message.get("role") == "tool" for message in history)
    assert any(
        message.get("role") == "assistant" and "24 psi" in str(message.get("content"))
        for message in history
    )


def test_the_conversation_reports_the_tools_it_used(session, tmp_path) -> None:
    toolkit = _toolkit(session)
    model = ScriptedModel([_call("get_current_setup", {}), _say("here it is")])
    talk = Conversation(toolkit, model, tmp_path / "chat.json")
    steps: list = []
    talk.say("what is the car set to?", on_step=steps.append)
    assert [step.call.name for step in steps] == ["get_current_setup"]


def test_a_message_never_answered_in_words_is_stopped(session, tmp_path) -> None:
    from acautotune.agent.loop import AgentError

    toolkit = _toolkit(session)
    model = ScriptedModel([_call("list_parameters", {})] * TURNS_PER_MESSAGE)
    talk = Conversation(toolkit, model, tmp_path / "chat.json")
    with pytest.raises(AgentError, match="did not answer"):
        talk.say("go")


def test_steady_laps_leave_out_the_out_lap(session, tmp_path) -> None:
    """`steady_laps_s` and `mean_steady_s` exclude lap 1 (`game_lap_number == 1`)."""
    spec, paths, _ = session
    raw, laps = _recorded_session()
    chosen = laps[0:6]
    speed_col = raw.columns.index("speed_kmh")
    lines = [",".join(raw.columns)]
    for row in range(chosen[0].start_row, chosen[-1].end_row + 1):
        values = list(raw.rows[row])
        values[speed_col] = 80.0
        lines.append(",".join("" if value is None else repr(value) for value in values))
    log = tmp_path / "with_outlap.csv"
    log.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    rig = ScriptedRig([log])
    toolkit = Toolkit(
        paths=paths,
        car_id="bmw_z4_gt3",
        track_id="magione",
        rig=rig,
        spec=spec,
        laps=5,
    )
    toolkit.take_the_session()
    try:
        measured = toolkit.run_stint(5)
    finally:
        toolkit.close()

    assert measured["counted_laps"] == 5
    assert len(measured["lap_times_s"]) == 5
    assert len(measured["steady_laps_s"]) == 4
    assert measured["steady_laps_s"] == measured["lap_times_s"][1:]
    assert measured["mean_steady_s"] == pytest.approx(
        sum(measured["steady_laps_s"]) / len(measured["steady_laps_s"]), abs=0.001
    )


def test_the_conversation_drives_and_verifies_dynamics_and_behavior(
    session, tmp_path
) -> None:
    """A conversational tuning session measures dynamics and checks behaviour (`R16`)."""
    toolkit = _toolkit(session)
    toolkit.take_the_session()
    try:
        model = ScriptedModel(
            [
                _call("run_stint", {"laps": 6}),
                _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
                _call("run_stint", {"laps": 6}),
                _say("The entry understeer was checked after raising PRESSURE_LF to 24 psi."),
            ]
        )
        talk = Conversation(toolkit, model, tmp_path / "chat.json")
        steps: list = []

        reply = talk.say("measure the car and fix the turn-in push", on_step=steps.append)
    finally:
        toolkit.close()

    assert "understeer" in reply
    assert [step.call.name for step in steps] == [
        "run_stint",
        "set_parameter",
        "run_stint",
    ]
    baseline_result = steps[0].result
    after_result = steps[2].result
    assert "dynamics" in baseline_result
    assert "rule_book" in baseline_result
    assert "dynamics" in after_result
    assert "behavior_check" in after_result
    assert "verdict" in after_result["behavior_check"]

