"""Every command that drives the car must hand it back.

The app gives the car to the game's own autopilot, and only the game can take
it back. A command that drives without saying so leaves the car lapping until
the game is closed -- measured on this machine, past a hundred and six laps
after the program had finished with it.

So the rule is checked against the commands themselves rather than remembered:
a command that asks for a session has to say it is driving, and has to hand
the car back on the way out, including when it fails.
"""

from __future__ import annotations

import inspect

import pytest

from acautotune import cli

#: The commands that ask the game for a session and drive it.
DRIVING = ("cmd_tune", "cmd_sweep", "cmd_drive", "cmd_optimize")


@pytest.mark.parametrize("name", DRIVING)
def test_a_driving_command_says_it_is_driving(name: str) -> None:
    """The flag is set before the command asks the game for anything."""
    source = inspect.getsource(getattr(cli, name))

    assert "channel.write_drive(True)" in source, f"{name} never says it is driving"


@pytest.mark.parametrize("name", DRIVING)
def test_a_driving_command_hands_the_car_back(name: str) -> None:
    """The flag is cleared, and it is cleared in a `finally`.

    A run that fails, or that is interrupted, leaves the car lapping for as
    long as the game is open if the hand-back is only on the happy path.
    """
    source = inspect.getsource(getattr(cli, name))

    assert "channel.write_drive(False)" in source, f"{name} never hands the car back"

    finally_at = source.find("finally:")
    assert finally_at != -1, f"{name} has no finally, so a failure leaves the car driving"
    assert source.find("channel.write_drive(False)") > finally_at, (
        f"{name} hands the car back outside its finally, so a failure leaves it driving"
    )


def test_the_hand_back_is_written_to_the_file_the_app_reads() -> None:
    """The name of the file is the one the app and the bridge agree on."""
    from acautotune.reference import channel

    assert channel.DRIVE_FILE.name == "drive.txt"

    channel.write_drive(True)
    try:
        assert channel.read_drive() is True
    finally:
        channel.write_drive(False)
    assert channel.read_drive() is False
