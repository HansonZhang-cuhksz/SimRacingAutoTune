"""The self-test that drives the bridge installed in the game.

On 26 October 2026 a sixteen-minute stint produced a log with a header and
no rows. The cause was one call in the bridge: `_read_values()` was called
without the plan the function needs, so every sample raised a `TypeError`
that the game swallowed without a word.

Nothing about that failure was visible from outside the game. The log
looked like a session that had not happened. These tests exist so that the
same class of failure is caught here, by the tool, before anyone is asked
to drive.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from acautotune.telemetry.bridge_check import check

REPO_BRIDGE = Path(__file__).resolve().parent.parent / "bridge" / "actelemetry" / "actelemetry.py"


def _install(root: Path, source: Path) -> Path:
    """Put a bridge file where the game keeps it, and return the install root."""
    folder = root / "apps" / "python" / "actelemetry"
    folder.mkdir(parents=True)
    shutil.copy2(source, folder / "actelemetry.py")
    return root


def test_the_bridge_in_this_repository_writes_rows(tmp_path: Path) -> None:
    """The build the tool ships must pass its own check."""
    result = check(_install(tmp_path, REPO_BRIDGE))

    assert result.ok, result.detail
    assert result.rows > 0, "the bridge wrote no rows"
    assert result.columns > 50, "the bridge wrote an implausible number of channels"


def test_a_bridge_that_loses_its_plan_is_caught(tmp_path: Path) -> None:
    """The 26 October bug, reintroduced, must be caught.

    The bridge was rewritten to fix the column plan, and the call that reads
    the channels was left calling the reader without the plan. Every sample
    raised. The game wrote the failure nowhere the driver could see it.
    """
    source = REPO_BRIDGE.read_text(encoding="utf-8")
    broken = source.replace("_read_values(_state[\"plan\"])", "_read_values()")
    assert broken != source, "the bridge no longer reads its plan this way"

    broken_file = tmp_path / "broken.py"
    broken_file.write_text(broken, encoding="utf-8")

    result = check(_install(tmp_path, broken_file))

    assert not result.ok, "a bridge that raises on every sample was reported as working"
    assert "raised" in result.detail or "no rows" in result.detail, result.detail


def test_a_bridge_that_never_writes_a_row_is_caught(tmp_path: Path) -> None:
    """A bridge that starts a log and then stops is caught too."""
    silent = tmp_path / "silent.py"
    silent.write_text(
        'import os\n'
        'import time\n'
        '\n'
        'import ac\n'
        'import acsys\n'
        '\n'
        'VERSION = "0.3.0"\n'
        '\n'
        '\n'
        'def acMain(ac_version):\n'
        '    return "silent"\n'
        '\n'
        '\n'
        'def acUpdate(deltaT):\n'
        '    return None\n',
        encoding="utf-8",
    )

    result = check(_install(tmp_path, silent))

    assert not result.ok
    assert "no log" in result.detail or "no rows" in result.detail, result.detail


def test_a_missing_bridge_is_reported_plainly(tmp_path: Path) -> None:
    result = check(tmp_path)

    assert not result.ok
    assert result.path is None
    assert "no telemetry bridge" in result.detail


def test_the_check_writes_nothing_outside_its_temporary_folder(tmp_path: Path) -> None:
    """The check must not touch the game, and must not touch the real logs."""
    install = _install(tmp_path, REPO_BRIDGE)
    before = sorted(p.name for p in install.rglob("*"))

    check(install)

    assert sorted(p.name for p in install.rglob("*")) == before


def test_the_check_leaves_the_game_modules_alone(tmp_path: Path) -> None:
    """The stand-in for the game's API must not stay in sys.modules."""
    import sys

    check(_install(tmp_path, REPO_BRIDGE))

    assert "ac" not in sys.modules
    assert "acsys" not in sys.modules
