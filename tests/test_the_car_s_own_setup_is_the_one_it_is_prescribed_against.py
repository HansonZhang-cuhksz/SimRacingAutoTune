"""The prescription starts from the car, not from a file the game has not
written yet.

The file the game keeps is written when the session ends. A change made in the
running session is not in it yet, so a prescription made against the file
starts from a number the car does not have.

Measured on this machine: the file said the front toe was at five and the
front-left pressure at nineteen, while the car was running with the toe at
two -- and the conversation prescribed a change from five to four.

So the app publishes what the game itself holds, the bridge relays it, and the
tool prefers it over the file.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.setups import SetupValues
from acautotune.reference import channel


def test_the_live_setup_is_read_as_the_game_published_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The values are the game's own, one per line."""
    path = tmp_path / "setup-current.txt"
    path.write_text("PRESSURE_LF=18\nTOE_OUT_LF=2\nARB_FRONT=4\n", encoding="utf-8")
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", path)

    found = channel.read_current_setup()

    assert found is not None
    assert found["PRESSURE_LF"] == pytest.approx(18.0)
    assert found["TOE_OUT_LF"] == pytest.approx(2.0)
    assert found["ARB_FRONT"] == pytest.approx(4.0)


def test_a_live_setup_that_is_not_there_reads_as_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", tmp_path / "nothing.txt")

    assert channel.read_current_setup() is None


def test_a_live_setup_with_a_value_that_is_not_a_number_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A line that is not a number says nothing, and does not spoil the rest."""
    path = tmp_path / "setup-current.txt"
    path.write_text("PRESSURE_LF=18\nNONSENSE=abc\n", encoding="utf-8")
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", path)

    found = channel.read_current_setup()

    assert found == {"PRESSURE_LF": pytest.approx(18.0)}


def test_the_fitted_setup_prefers_what_the_car_is_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The car's own value wins over the file's."""
    from acautotune import cli

    file_setup = SetupValues(
        values={"PRESSURE_LF": 19.0, "TOE_OUT_LF": 5.0}, text="[PRESSURE_LF]\nVALUE=19\n"
    )
    monkeypatch.setattr(cli, "_fitted_setup", cli._fitted_setup)
    monkeypatch.setattr(
        "acautotune.ac.setups.last_setup_path", lambda root, car: tmp_path / "last.ini"
    )
    monkeypatch.setattr(
        "acautotune.ac.setups.read_setup", lambda path: file_setup
    )
    live = tmp_path / "setup-current.txt"
    live.write_text("PRESSURE_LF=18\nTOE_OUT_LF=2\n", encoding="utf-8")
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", live)

    paths = type("Paths", (), {"setups_root": tmp_path})()
    fitted = cli._fitted_setup(paths, "bmw_z4_gt3")

    assert fitted.get("PRESSURE_LF") == pytest.approx(18.0)
    assert fitted.get("TOE_OUT_LF") == pytest.approx(2.0)


def test_the_fitted_setup_falls_back_to_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no game running, the file is the only thing there is."""
    from acautotune import cli

    file_setup = SetupValues(values={"PRESSURE_LF": 19.0})
    monkeypatch.setattr(
        "acautotune.ac.setups.last_setup_path", lambda root, car: tmp_path / "last.ini"
    )
    monkeypatch.setattr("acautotune.ac.setups.read_setup", lambda path: file_setup)
    monkeypatch.setattr(
        channel, "SETUP_CURRENT_FILE", tmp_path / "nothing.txt"
    )

    paths = type("Paths", (), {"setups_root": tmp_path})()
    fitted = cli._fitted_setup(paths, "bmw_z4_gt3")

    assert fitted.get("PRESSURE_LF") == pytest.approx(19.0)


def test_an_adjustment_the_file_does_not_have_is_not_added(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The game may offer an adjustment the saved file does not carry.

    Writing it into the file would add a section the car never had, so it is
    left out.
    """
    from acautotune import cli

    file_setup = SetupValues(values={"PRESSURE_LF": 19.0})
    monkeypatch.setattr(
        "acautotune.ac.setups.last_setup_path", lambda root, car: tmp_path / "last.ini"
    )
    monkeypatch.setattr("acautotune.ac.setups.read_setup", lambda path: file_setup)
    live = tmp_path / "setup-current.txt"
    live.write_text("PRESSURE_LF=18\nSOMETHING_ELSE=3\n", encoding="utf-8")
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", live)

    paths = type("Paths", (), {"setups_root": tmp_path})()
    fitted = cli._fitted_setup(paths, "bmw_z4_gt3")

    assert fitted.get("PRESSURE_LF") == pytest.approx(18.0)
    assert fitted.get("SOMETHING_ELSE") is None


def test_the_app_publishes_the_setup_the_game_holds() -> None:
    """The app is the only one that knows, so the app is the one that says."""
    app = (
        Path(__file__).resolve().parent.parent
        / "lua"
        / "ACAutoTune"
        / "ACAutoTune.lua"
    ).read_text(encoding="utf-8")

    assert "getSetupSpinners" in app
    assert "setup.current" in app


def test_the_bridge_relays_the_setup_the_app_published() -> None:
    """The app's answer has to reach the file the program reads."""
    bridge = (
        Path(__file__).resolve().parent.parent
        / "bridge"
        / "actelemetry"
        / "actelemetry.py"
    ).read_text(encoding="utf-8")

    assert "SETUP_CURRENT_KEY" in bridge
    assert "SETUP_CURRENT_FILE" in bridge


def test_a_setup_published_for_another_car_is_not_this_car_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The published setup is the one car running in the game.

    A setup published for the M3 E30 says nothing about the Z4 GT3, and a
    prescription made from it would be a prescription about the wrong car.
    """
    published = tmp_path / "setup-current.txt"
    published.write_text(
        "car=bmw_m3_e30\nPRESSURE_LF=18\nTOE_OUT_LF=2\n", encoding="utf-8"
    )
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", published)

    assert channel.the_current_setup_for("bmw_z4_gt3") is None
    assert channel.the_current_setup_for("bmw_m3_e30") is not None


def test_a_published_setup_without_a_car_is_used_for_any_car(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file with no car named in it says nothing about which car it is.

    It is used rather than discarded, because the game does not always say
    which car is running -- and a setup that is wrong for the car is a
    prescription against the wrong car.
    """
    published = tmp_path / "setup-current.txt"
    published.write_text("PRESSURE_LF=18\n", encoding="utf-8")
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", published)

    assert channel.the_current_setup_for("bmw_z4_gt3") is not None


def test_a_running_session_is_recorded_by_what_the_app_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The game writes its setup file when the session ends, so a session that
    is still running is not in it.

    The app publishes the setup while the session runs, and that is the
    record of what the car was actually running -- which is what says whether
    a change reached the car at all.
    """
    import os
    from datetime import datetime, timedelta

    from acautotune.ac import setups

    log = tmp_path / "ac-20261029-235332.csv"
    log.write_text("time_s,speed_kmh\n0.0,120.0\n", encoding="utf-8")
    started = datetime.now() - timedelta(minutes=2)
    published = tmp_path / "setup-current.txt"
    published.write_text("PRESSURE_LF=19\nTOE_OUT_LF=4\n", encoding="utf-8")
    os.utime(published, (started.timestamp(), started.timestamp()))
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", published)
    monkeypatch.setattr(
        setups, "setup_between", lambda root, car, start, end: None
    )

    found = setups.session_setup(tmp_path, "bmw_z4_gt3", log)

    assert found is not None
    assert found.get("TOE_OUT_LF") == pytest.approx(4.0)
    assert found.get("PRESSURE_LF") == pytest.approx(19.0)


def test_a_setup_published_after_the_session_is_not_the_session_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A setup published after the session ended is one the driver changed
    afterwards.

    The app publishes the setup when it changes, so the file's timestamp is
    when the setup last changed. A setup published after the session is over is
    a setup the driver put on the car afterwards, and it is not the one that
    session ran.
    """
    import os
    from datetime import datetime, timedelta

    from acautotune.ac import setups

    log = tmp_path / "ac-20261029-235332.csv"
    log.write_text("time_s,speed_kmh\n0.0,120.0\n", encoding="utf-8")
    published = tmp_path / "setup-current.txt"
    published.write_text("PRESSURE_LF=19\n", encoding="utf-8")
    later = (datetime.now() + timedelta(hours=3)).timestamp()
    os.utime(published, (later, later))
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", published)
    monkeypatch.setattr(
        setups, "setup_between", lambda root, car, start, end: None
    )

    assert setups.session_setup(tmp_path, "bmw_z4_gt3", log) is None


def test_a_setup_published_before_the_session_is_the_session_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A setup published before the session is the setup the session ran.

    The setup did not change between the publication and the session, so the
    session ran it -- and the session is the thing being asked about.
    Measured on this machine: the app published the setup at 23:53 and the
    sessions ran from 00:14 and from 00:21. The setup had not changed between
    them.
    """
    import os
    from datetime import datetime, timedelta

    from acautotune.ac import setups

    log = tmp_path / "ac-20261029-235332.csv"
    log.write_text("time_s,speed_kmh\n0.0,120.0\n", encoding="utf-8")
    published = tmp_path / "setup-current.txt"
    published.write_text("PRESSURE_LF=19\nTOE_OUT_LF=4\n", encoding="utf-8")
    earlier = (datetime.now() - timedelta(hours=1)).timestamp()
    os.utime(published, (earlier, earlier))
    monkeypatch.setattr(channel, "SETUP_CURRENT_FILE", published)
    monkeypatch.setattr(
        setups, "setup_between", lambda root, car, start, end: None
    )

    found = setups.session_setup(tmp_path, "bmw_z4_gt3", log)

    assert found is not None
    assert found.get("TOE_OUT_LF") == pytest.approx(4.0)
