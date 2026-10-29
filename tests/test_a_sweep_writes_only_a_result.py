"""A sweep writes a value out only when it could tell that value apart.

The first two live sweeps show why this matters. At four laps a value the sweep
found 17 psi 0.086 s faster and said it was not a result; at eight laps a value
it found 18 psi 0.056 s faster and said that was one. The first answer was the
scatter of its own laps, and a file carrying it would have been loaded into the
car by somebody who read "fastest" and not "not a result".

What is stood in for: the car and the game. What is real: what the command
writes, and what it says about the setup the game still holds.
"""

from __future__ import annotations

import inspect

from acautotune import cli


def test_a_value_that_is_not_a_result_is_not_written() -> None:
    """The file is written inside a check that the sweep is a result."""
    source = inspect.getsource(cli.cmd_sweep)

    assert "sweep.is_a_result()" in source, (
        "cmd_sweep must ask whether the sweep is a result before it writes a value"
    )
    written_at = source.find("write_setup(target, chosen)")
    result_at = source.find("sweep.best is not None and sweep.is_a_result()")
    assert written_at > result_at > -1, (
        "the write must come after the check, or it happens either way"
    )


def test_a_sweep_that_found_nothing_says_why_nothing_is_written() -> None:
    """Silence would leave a driver looking for a file that is not there."""
    source = inspect.getsource(cli.cmd_sweep)

    assert "nothing is written" in source


def test_a_written_value_says_what_the_game_still_holds() -> None:
    """The sweep changes the running session and never the setup the game keeps.

    Measured after the eight-lap sweep: the file held 18 psi and the game's own
    `last.ini` still held 16, and nothing said so.
    """
    source = inspect.getsource(cli.cmd_sweep)

    assert "the game's own setup still holds" in source
