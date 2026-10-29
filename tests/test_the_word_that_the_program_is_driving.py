"""The word that the program is driving carries the time it was written.

The patch keeps whatever was written into its storage last, so an answer on its
own cannot say whether the program is still there. Measured on this machine,
twice: a stint whose car was being driven at a hundred kilometres an hour was
parked by the app four seconds after the game loaded the app again, because the
answer it read was the "not driving" the run before had left behind. The car
coasted to a stop in the middle of a lap and the session counted nothing more.

So the answer carries the time it was written, the program keeps writing it
while it waits, and a word older than `DRIVE_FRESH_S` is a program that has
gone. That last part is also what hands a killed program's car back: a latch
would leave it lapping with nobody watching, which is the fault the flag was
introduced for in the first place.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

from acautotune.reference import channel


def test_the_answer_carries_the_time_it_was_written(tmp_path: Path) -> None:
    channel.write_drive(True, now=1000.0)

    text = channel.DRIVE_FILE.read_text(encoding="utf-8")

    assert "active=1" in text
    assert "written_at=1000.000" in text


def test_the_answer_comes_before_the_time(tmp_path: Path) -> None:
    """A reader that catches the file half written still has the answer."""
    channel.write_drive(True, now=1000.0)

    lines = channel.DRIVE_FILE.read_text(encoding="utf-8").splitlines()

    assert lines[0].startswith("active=")


def test_handing_the_car_back_is_stamped_too() -> None:
    """The time of a stop is what tells a live stop from an old one."""
    channel.write_drive(False, now=2000.0)

    text = channel.DRIVE_FILE.read_text(encoding="utf-8")

    assert "active=0" in text
    assert "written_at=2000.000" in text


def test_the_word_is_written_again_only_once_a_heartbeat(
    monkeypatch,
) -> None:
    """A wait that looks every tenth of a second does not write every time."""
    monkeypatch.setattr(channel, "_written_at", 0.0)

    assert channel.keep_driving(now=100.0) is True
    assert channel.keep_driving(now=100.0 + channel.HEARTBEAT_S / 2.0) is False
    assert channel.keep_driving(now=100.0 + channel.HEARTBEAT_S) is True


def test_the_heartbeat_is_much_shorter_than_the_freshness() -> None:
    """A word that expires between two heartbeats would park a driving car."""
    assert channel.HEARTBEAT_S * 4 <= channel.DRIVE_FRESH_S


def test_the_bridge_passes_the_time_on(
    bridge: ModuleType, tmp_path: Path, monkeypatch
) -> None:
    """What the program wrote is what the app can read."""
    (tmp_path / bridge.DRIVE_FILE).write_text(
        "active=1\nwritten_at=1793280000.000\n", encoding="utf-8"
    )
    bridge._state["config"] = {"output_dir": str(tmp_path), "sample_hz": 50.0}
    stored: dict[str, object] = {}
    monkeypatch.setattr(
        bridge.ac, "ext_storeLua", lambda key, value: stored.__setitem__(key, value),
        raising=False,
    )

    bridge._relay_drive()

    assert stored[bridge.DRIVE_KEY] == "1"
    assert stored[bridge.DRIVE_WRITTEN_KEY] == "1793280000.000"


def test_the_bridge_says_nothing_about_a_file_it_has_not_got(
    bridge: ModuleType, tmp_path: Path, monkeypatch
) -> None:
    """The app keeps the answer it has rather than being told a wrong one."""
    bridge._state["config"] = {"output_dir": str(tmp_path), "sample_hz": 50.0}
    stored: dict[str, object] = {}
    monkeypatch.setattr(
        bridge.ac, "ext_storeLua", lambda key, value: stored.__setitem__(key, value),
        raising=False,
    )

    bridge._relay_drive()

    assert stored == {}
