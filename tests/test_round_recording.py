"""Tests for what the loop records as it goes.

The search is only as good as its memory: if a four-round run records the last
round and forgets the three before it, then the command that says which setup
was fastest is choosing from one round out of four, and the answer it gives is
not the answer to the question it was asked.

The log these use is a real one, cut down to its first two laps so that a
handful of verifications do not each read forty megabytes. The columns, the
values and the lap accounting are the game's own.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

import pytest

from acautotune.diagnosis.atlas import Atlas
from acautotune.telemetry.features import analyse
from acautotune.telemetry.ingest import read_log

ROOT = Path(__file__).resolve().parents[1]
FULL_LOG = ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"
AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not FULL_LOG.is_file() or not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the recorded log or the game is not on this machine",
)


@pytest.fixture(scope="module")
def short_log(tmp_path_factory) -> Path:
    """The real log cut to its first two counted laps.

    The header and the rows are the game's own; only the length is reduced, so
    that a test which verifies several rounds does not read the whole session
    each time.
    """
    log = read_log(FULL_LOG)
    laps = analyse(log).valid_laps
    assert len(laps) >= 2, "the recorded log must hold two laps for this test"

    wanted = range(laps[0].start_row, laps[1].end_row + 1)
    header = ",".join(log.columns)
    lines = [header]
    for row in wanted:
        values = log.rows[row]
        lines.append(",".join("" if value is None else repr(value) for value in values))

    path = tmp_path_factory.mktemp("log") / "cut.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


def _run(paths, atlas, log: Path, parameter: str, before: float, after: float) -> None:
    from acautotune.cli import _verify_round

    _verify_round(
        paths,
        Namespace(car="bmw_z4_gt3", track="magione", at="magione"),
        atlas,
        log,
        log,
        parameter,
        before,
        after,
        "understeer-overall",
    )


@pytest.fixture(scope="module")
def paths():
    from acautotune.paths import discover

    return discover()


def test_a_verified_round_is_recorded_once(tmp_path: Path, short_log: Path, paths) -> None:
    atlas = Atlas.load(tmp_path / "atlas.json")

    _run(paths, atlas, short_log, "ARB_FRONT", 4.0, 3.0)

    again = Atlas.load(tmp_path / "atlas.json")
    assert len(again.responses) == 1
    response = again.responses[0]
    assert response.parameter == "ARB_FRONT"
    assert response.before == pytest.approx(4.0)
    assert response.after == pytest.approx(3.0)
    assert response.rule_id == "understeer-overall"
    assert response.lap_time_after_s is not None


def test_each_round_adds_a_record_and_the_best_is_chosen_from_all_of_them(
    tmp_path: Path, short_log: Path, paths
) -> None:
    """Three rounds of the loop must leave three records, and the setup the
    driver is left with is chosen from all three rather than the last."""
    atlas = Atlas.load(tmp_path / "atlas.json")

    _run(paths, atlas, short_log, "ARB_FRONT", 5.0, 4.0)
    _run(paths, atlas, short_log, "ARB_FRONT", 4.0, 3.0)
    _run(paths, atlas, short_log, "SPRING_RATE_LF", 170.0, 160.0)

    again = Atlas.load(tmp_path / "atlas.json")
    assert len(again.responses) == 3
    assert [response.parameter for response in again.responses] == [
        "ARB_FRONT",
        "ARB_FRONT",
        "SPRING_RATE_LF",
    ]

    best = again.best("bmw_z4_gt3", "magione")
    assert best is not None
    assert best.lap_time_after_s == pytest.approx(
        min(response.lap_time_after_s for response in again.responses)
    )


def test_a_round_that_cannot_tell_says_so(
    tmp_path: Path, short_log: Path, paths, monkeypatch, capsys
) -> None:
    """Not being able to tell whether the change reached the car is not the
    same as its having reached it, and the round says which of the two it is."""
    from acautotune import cli

    monkeypatch.setattr(cli, "session_setup", lambda *a, **k: None)

    atlas = Atlas.load(tmp_path / "atlas.json")
    _run(paths, atlas, short_log, "ARB_FRONT", 4.0, 3.0)

    printed = capsys.readouterr().out
    assert "did not record which setup this session ran" in printed
    assert "cannot be checked" in printed
    # the round is still measured, because its laps are real even when the
    # setup the car ran is unknown
    assert len(Atlas.load(tmp_path / "atlas.json").responses) == 1


def test_a_recorded_setup_that_lacks_the_adjustment_says_so(
    tmp_path: Path, short_log: Path, paths, monkeypatch, capsys
) -> None:
    from acautotune import cli
    from acautotune.ac.setups import SetupValues

    monkeypatch.setattr(
        cli, "session_setup", lambda *a, **k: SetupValues(values={"ARB_REAR": 5.0})
    )

    atlas = Atlas.load(tmp_path / "atlas.json")
    _run(paths, atlas, short_log, "ARB_FRONT", 4.0, 3.0)

    printed = capsys.readouterr().out
    assert "does not carry ARB_FRONT" in printed
