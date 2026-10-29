"""What a test must never do: drive the driver's own car.

The file that tells the app in the game whether the program is driving is read
by the app while the game runs. A test that wrote the real one would hand the
driver's car to the autopilot and set it lapping -- which is not a hypothesis.

Measured: a suite run with the game open left that file saying `active=1`, and
the car was being taken over by an app that had been told to drive by a test.

So the file is a scratch file in the tests, and these say so.
"""

from __future__ import annotations

from pathlib import Path

from acautotune.reference import channel


def test_a_test_does_not_write_the_drive_file_the_app_reads(no_real_state) -> None:
    """The file the loop writes during a test is not the one in the project."""
    real = Path(__file__).resolve().parents[1] / "var" / "telemetry" / "drive.txt"

    assert real != channel.DRIVE_FILE, (
        "a test would write the file the app in the game reads, and the app would "
        "drive the driver's car"
    )


def test_the_scratch_file_is_written_and_read(no_real_state) -> None:
    """The redirection is a working file, not a patch that only looks right."""
    channel.write_drive(True)

    assert channel.DRIVE_FILE.is_file()
    assert channel.read_drive() is True

    channel.write_drive(False)

    assert channel.read_drive() is False
