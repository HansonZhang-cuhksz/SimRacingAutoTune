from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.reference.rig import Rig
from acautotune.reference.session import DriveReport
from acautotune.telemetry.features import analyse
from acautotune.telemetry.ingest import read_log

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


class MockRig:
    def __init__(self, log: Path) -> None:
        self.log = log
        self.drives: list[dict] = []
        self.restarts = 0
        self.asks: list[tuple[str, float, int]] = []

    def wait(self, timeout_s: float, hint: str = ""):
        return object()

    def restart(self) -> None:
        self.restarts += 1

    def drive(
        self,
        laps: int,
        folder: Path,
        previous: Path | None,
        restart_expected: bool = True,
        on_lap: object | None = None,
    ) -> DriveReport:
        self.drives.append(
            {
                "laps": laps,
                "folder": folder,
                "previous": previous,
                "restart_expected": restart_expected,
            }
        )
        if callable(on_lap):
            for i in range(1, laps + 1):
                on_lap(i, laps, len(self.drives) * laps + i)
        # Return 8 laps
        return DriveReport(laps=[72000] * laps, log=self.log, connected=True)

    def ask(self, key: str, value: float, request: int) -> dict:
        self.asks.append((key, value, request))
        return {"result": "applied", "request": request}

    def close(self) -> None:
        pass


def test_cmd_optimize_drives_without_restarting_between_stints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Subsequent stints in cmd_optimize must pass restart_expected=False so
    the ongoing session is continued without timing out waiting for a restart."""
    telemetry_log = tmp_path / "ac-simulated.csv"
    # Copy full log content so features.analyse succeeds
    telemetry_log.write_text(FULL_LOG.read_text(encoding="utf-8"), encoding="utf-8")

    mock_rig = MockRig(telemetry_log)
    rig_obj = Rig(
        wait=mock_rig.wait,
        restart=mock_rig.restart,
        drive=mock_rig.drive,
        ask=mock_rig.ask,
        close=mock_rig.close,
    )
    monkeypatch.setattr(cli, "_rig", rig_obj)
    monkeypatch.setattr(cli, "_STARTED_THE_GAME", False)
    monkeypatch.setattr(cli, "_start_the_game_if_asked", lambda *a, **k: True)
    monkeypatch.setattr(cli, "_wait_for_the_session", lambda *a, **k: None)

    progress_events: list[tuple[str, object]] = []

    def on_progress(kind: str, text: object) -> None:
        progress_events.append((kind, text))

    args = argparse.Namespace(
        install=None,
        documents=None,
        content_manager=None,
        car="bmw_z4_gt3",
        track="magione",
        layout="",
        parameters="ARB_FRONT",
        laps=8,
        evaluations=2,
        max_stalled=2,
        prior_radius=1.0,
        model_radius=0.25,
        epsilon=None,
        sensitivity_file=None,
        envelope=False,
        bound_noise=0.0,
        wait=10.0,
        car_index=0,
        launch=False,
        on_progress=on_progress,
    )

    code = cli.cmd_optimize(args)
    assert code == 0

    assert len(mock_rig.drives) >= 2, "must drive baseline and at least one proposal"
    # The first stint (baseline) has previous=None
    assert mock_rig.drives[0]["previous"] is None
    # Subsequent stints must have restart_expected=False
    for stint in mock_rig.drives[1:]:
        assert stint["restart_expected"] is False, (
            "ongoing stint must not expect a session restart"
        )
    # rig.restart() should not be called between stints (restarts == 0)
    assert mock_rig.restarts == 0, (
        "the car stays on track between stints rather than restarting"
    )

    # Must receive lap progress updates
    lap_events = [e for e in progress_events if e[0] == "lap"]
    assert len(lap_events) >= 16, "must report lap progress for both stints"

    # Must receive step notifications starting with Stint 1
    step_events = [e for e in progress_events if e[0] == "step"]
    assert len(step_events) >= 2, "must report step completion for baseline and proposal"
    assert "Stint 1 complete" in step_events[0][1]

    # Must receive setup change notifications and stint history in thought events
    thought_events = [str(e[1]) for e in progress_events if e[0] == "thought"]
    assert any("Setup change applied:" in t for t in thought_events), (
        "must report setup parameter changes in realtime thought messages"
    )
    assert any("Testing setup change in Stint 2" in t for t in thought_events), (
        "must report active proposal setup change in realtime thought messages"
    )
    assert any("Stint 1 complete" in t for t in thought_events), (
        "must persist completed stint results in realtime thought messages"
    )


def test_cmd_optimize_supports_multi_parameter_domain_without_single_change_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An experiment can change multiple parameters without raising
    'one experiment must change exactly one declared parameter'."""
    telemetry_log = tmp_path / "ac-simulated.csv"
    telemetry_log.write_text(FULL_LOG.read_text(encoding="utf-8"), encoding="utf-8")

    mock_rig = MockRig(telemetry_log)
    rig_obj = Rig(
        wait=mock_rig.wait,
        restart=mock_rig.restart,
        drive=mock_rig.drive,
        ask=mock_rig.ask,
        close=mock_rig.close,
    )
    monkeypatch.setattr(cli, "_rig", rig_obj)
    monkeypatch.setattr(cli, "_STARTED_THE_GAME", False)
    monkeypatch.setattr(cli, "_start_the_game_if_asked", lambda *a, **k: True)
    monkeypatch.setattr(cli, "_wait_for_the_session", lambda *a, **k: None)

    args = argparse.Namespace(
        install=None,
        documents=None,
        content_manager=None,
        car="bmw_z4_gt3",
        track="magione",
        layout="",
        parameters="ARB_FRONT,PRESSURE_LF",
        laps=8,
        evaluations=3,
        max_stalled=2,
        prior_radius=1.0,
        model_radius=0.25,
        epsilon=None,
        sensitivity_file=None,
        envelope=False,
        bound_noise=0.0,
        wait=10.0,
        car_index=0,
        launch=False,
        on_progress=None,
    )

    code = cli.cmd_optimize(args)
    assert code == 0
    assert len(mock_rig.drives) >= 2
    # Verify rig.ask was invoked successfully for the requested parameters
    assert len(mock_rig.asks) >= 1
