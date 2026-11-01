"""A log that says whose car it was.

The bridge writes the car's name and the track's name into the log's own
sidecar, and the tool checks them. The point is that a log without them can be
read against any car's own files -- its mass, its tyres, its setup, its damper
bands -- and every number taken from it would then be wrong without anything
saying so.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car
from acautotune.paths import discover
from acautotune.telemetry import car_of_log

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
BUNDLE = (
    Path(__file__).resolve().parents[1]
    / "bridge"
    / "actelemetry"
    / "actelemetry.py"
)

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


def _log_with_meta(**meta: str):
    """A log whose sidecar says the given things."""
    from acautotune.telemetry.ingest import TelemetryLog

    return TelemetryLog(
        path=Path("session.csv"),
        columns=["time_s", "speed_kmh"],
        rows=[[0.0, 0.0]],
        meta=dict(meta),
    )


@pytest.fixture(scope="module")
def spec():
    return read_car(discover().install_root, "bmw_z4_gt3")


def test_the_car_reads_the_name_the_game_gives_it(spec) -> None:
    """The name in the car's own files is the name the game reports."""
    assert spec.screen_name == "BMW Z4 GT3"


def test_a_log_that_names_the_same_car_is_right(spec) -> None:
    log = _log_with_meta(car_name="BMW Z4 GT3")

    assert car_of_log.the_car_is_wrong(log, spec) is None


def test_the_name_is_compared_without_its_spacing(spec) -> None:
    """The game and the files may write the same name differently."""
    log = _log_with_meta(car_name="bmw z4 gt3")

    assert car_of_log.the_car_is_wrong(log, spec) is None


def test_the_folder_name_is_the_same_car(spec) -> None:
    """The game may call a car by the folder it lives in."""
    log = _log_with_meta(car_name="bmw_z4_gt3")

    assert car_of_log.the_car_is_wrong(log, spec) is None


def test_a_shorter_car_is_not_this_one(spec) -> None:
    """The road car and the racing car are different cars.

    The install has both, and the names of one are the beginning of the other's.
    """
    log = _log_with_meta(car_name="BMW Z4")

    assert car_of_log.the_car_is_wrong(log, spec) is not None


def test_a_log_of_another_car_is_wrong(spec) -> None:
    log = _log_with_meta(car_name="Cadillac CT5-V Blackwing")

    reason = car_of_log.the_car_is_wrong(log, spec)

    assert reason is not None
    assert "Cadillac CT5-V Blackwing" in reason
    assert "bmw_z4_gt3" in reason


def test_a_log_that_says_nothing_is_not_wrong(spec) -> None:
    """It is silent, not wrong, and the tool says which of the two it is."""
    log = _log_with_meta()

    assert car_of_log.the_car_is_wrong(log, spec) is None
    assert car_of_log.the_car_is_not_sayable(log) is not None


def test_the_track_is_read_when_the_log_says_it(spec) -> None:
    log = _log_with_meta(car_name="BMW Z4 GT3", track_name="magione")

    assert car_of_log.which_track(log) == "magione"


def test_a_number_is_not_the_name_of_a_track() -> None:
    """Measured: a bridge at 0.6.0 wrote the track as -1.

    The game answered the track question with an error code while the car
    question answered with a name at the same moment. A number read as a track
    says the session was driven somewhere it was not, and the diagnosis would
    then tell the driver the log was from another track.
    """
    log = _log_with_meta(track_name="-1")

    assert car_of_log.which_track(log) is None


def test_a_number_is_not_the_name_of_a_car(spec) -> None:
    """The same answer on the car side is silence, not another car."""
    log = _log_with_meta(car_name="-1")

    assert car_of_log.whose_car(log, spec) is None
    assert car_of_log.the_car_is_wrong(log, spec) is None
    assert car_of_log.the_car_is_not_sayable(log) is not None


def test_the_bridge_writes_the_car_and_the_track() -> None:
    """The bridge asks the game and writes both down."""
    text = BUNDLE.read_text(encoding="utf-8")

    assert "ac.getCarName(0)" in text
    assert "ac.getTrackName()" in text
    assert "car_name=" in text
    assert "track_name=" in text


def test_every_command_that_reads_a_log_against_a_car_checks_it() -> None:
    """A measurement of one car read against another is a measurement of neither.

    Every command that takes a log and a car has to ask which car the log was
    written in: `grip`, `diagnose`, `predict`, `chat`, and the loop's check of
    one session against another.
    """
    import inspect

    from acautotune import cli

    for name in ("cmd_grip", "cmd_diagnose", "cmd_predict", "_assistant_chat"):
        source = inspect.getsource(getattr(cli, name))
        assert "the_car_is_wrong" in source, f"{name} does not check the car"
        assert "the_car_is_not_sayable" in source, f"{name} does not say when it cannot"

    loop = inspect.getsource(cli._verify_round)
    assert "car_of_log" in loop, "the loop compares two sessions without checking the car"


def test_the_bridge_is_the_build_the_tool_was_written_against() -> None:
    """The tool reads the expected version out of the bundle, so the two move
    together and a stale build in the game is noticed.

    What is checked is that the expected version is the bundle's own, read from
    the file the game is given, rather than a number written down twice.
    """
    from acautotune.telemetry.bridge import _version_of, state

    paths = discover()
    found = state(paths.install_root)

    assert found.expected is not None
    assert found.expected == _version_of(BUNDLE)
    assert "car_name" in BUNDLE.read_text(encoding="utf-8")
