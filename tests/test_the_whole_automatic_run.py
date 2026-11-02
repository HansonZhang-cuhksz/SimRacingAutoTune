"""The whole automatic run, from the first stint to the setup it leaves.

What is stood in for: the model (a scripted one that answers with set tool
calls) and the game (a rig whose stints are the recorded session's slices).
What is real: the tunnel's validation and its one-change gate, the
measurement of each stint, the judgment of the change against the incumbent,
the putting back of a change that was worse, and the setup file the run
leaves behind.

This is the one test that says the whole thing works: the program drives the
stints, the model prescribes, the measurements decide, and the car is left in
the setup that was measured to be the best.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from acautotune.ac.setups import read_setup
from acautotune.agent.autotune import autotune
from acautotune.agent.client import ChatReply, ToolCall
from acautotune.reference.session import DriveReport

ROOT = Path(__file__).resolve().parents[1]
AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
FULL_LOG = ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"

pytestmark = [
    pytest.mark.skipif(
        not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir()
        or not FULL_LOG.is_file(),
        reason="the recorded log or the game is not on this machine",
    )
]


def _stint_files(folder: Path, count: int) -> list[Path]:
    """`count` sessions cut from the recorded one."""
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    folder.mkdir(parents=True, exist_ok=True)
    log = read_log(FULL_LOG)
    laps = analyse(log).valid_laps
    windows = [(2, 8), (4, 10), (12, 17), (8, 14)]
    written = []
    for number in range(count):
        first, last = windows[number % len(windows)]
        chosen = laps[first:last]
        lines = [",".join(log.columns)]
        for row in range(chosen[0].start_row, chosen[-1].end_row + 1):
            values = log.rows[row]
            lines.append(",".join("" if value is None else repr(value) for value in values))
        path = folder / f"ac-20261102-1200{number:02d}.csv"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        written.append(path)
    return written


class Rig:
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


class Model:
    """The model stood in for: one change, then the report."""

    def __init__(self, replies: list) -> None:
        self.replies = list(replies)
        self.seen: list[list[dict]] = []

    def complete(self, messages, tools=None):
        self.seen.append([dict(message) for message in messages])
        return self.replies.pop(0)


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


@pytest.fixture
def run_parts(tmp_path, monkeypatch):
    """The car, the scratch folder, the rig and the toolkit."""
    from acautotune.ac.cars import read_car
    from acautotune.agent import tools as tools_module
    from acautotune.paths import AcPaths

    spec = read_car(AC_ROOT, "bmw_z4_gt3")
    paths = AcPaths(install_root=AC_ROOT, documents_root=tmp_path)
    telemetry = tmp_path / "telemetry"
    telemetry.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(tools_module, "_telemetry_folder", lambda: telemetry)

    # The car stands in a setup of its own: the run builds the setup it
    # leaves behind from the one the car is in.
    from acautotune.ac.setups import SetupValues, write_setup

    values = {
        key: (0.0 if spec.parameter(key).stores_click_index else spec.parameter(key).minimum)
        for key in spec.parameter_keys
    }
    write_setup(
        paths.setups_root / "bmw_z4_gt3" / "generic" / "last.ini",
        SetupValues(values=values),
    )

    logs = _stint_files(telemetry / "sessions", 8)
    rig = Rig(logs)
    toolkit = tools_module.Toolkit(
        paths=paths,
        car_id="bmw_z4_gt3",
        track_id="magione",
        rig=rig,
        spec=spec,
        laps=6,
    )
    return toolkit, rig, paths, tmp_path


def test_the_run_leaves_the_car_in_the_setup_it_measured_to_be_the_best(
    run_parts,
) -> None:
    """The whole run, and the file it leaves.

    The model makes one change. The stint measures it. The change is slower
    than the baseline, so it is put back, and the file the run writes carries
    the baseline's setup -- the one that was measured to be the best.
    """
    toolkit, rig, paths, tmp_path = run_parts
    model = Model(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 26.0}),
            _say("the report: the pressure change cost time and was put back"),
        ]
    )

    result = autotune(
        toolkit,
        model,
        stints=2,
        transcript_path=tmp_path / "agent.json",
        evidence_path=tmp_path / "evidence.json",
    )

    assert rig.drives == 2, "the baseline and the stint that measured the change"
    assert result.stints == 2
    assert result.report.startswith("the report")
    assert result.setup_path.is_file()

    written = read_setup(result.setup_path)
    baseline = result.records[0].values["PRESSURE_LF"]
    assert written.get("PRESSURE_LF") == baseline
    assert written.get("PRESSURE_LF") != 26.0, "the change that was worse is not in it"

    # The change was asked for, and put back through the channel.
    assert rig.asks[0] == ("PRESSURE_LF", 26.0, 1)
    assert rig.asks[-1] == ("PRESSURE_LF", baseline, 2)

    # And the evidence says what happened.
    evidence = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert evidence["incumbent"] == result.incumbent
    assert len(evidence["stints"]) == 2
    assert evidence["stints"][1]["change"]["key"] == "PRESSURE_LF"


def test_the_run_writes_the_setup_file_the_owner_can_load(run_parts) -> None:
    """The file is where the game reads setups from.

    It lands in the car's own folder for the track, under the name the
    optimizer's own result uses, so that the two roads lead to the same
    place.
    """
    toolkit, rig, paths, tmp_path = run_parts
    model = Model(
        [
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 26.0}),
            _say("the report"),
        ]
    )

    result = autotune(toolkit, model, stints=2, transcript_path=tmp_path / "a.json")

    assert result.setup_path == (
        paths.setups_root / "bmw_z4_gt3" / "magione" / "autotune-result.ini"
    )
    assert result.setup_path.is_file()
