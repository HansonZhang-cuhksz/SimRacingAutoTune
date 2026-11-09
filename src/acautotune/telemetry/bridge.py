"""Which build of the in-game bridge is actually installed.

The bridge is an Assetto Corsa app that the user has to install, and a
bridge that is one version behind writes a log the tool has to repair
before it can be read. That is a silent trap: nothing fails, the numbers
are just labelled wrongly.

So the tool asks. It reads the version out of the copy in the game's
`apps/python` folder and compares it with the copy it was written against,
and says so when they differ. The driver then knows the log will need the
repair script, or that the next stint will be logged cleanly.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..paths import app_root

#: The bridge source the tool was written against.
BUNDLE = app_root() / "bridge" / "actelemetry" / "actelemetry.py"

_VERSION = re.compile(r"""^VERSION\s*=\s*["']([^"']+)["']""", re.MULTILINE)


def _version_of(path: Path) -> str | None:
    """The version a bridge source declares, or None when it declares none."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = _VERSION.search(text)
    return found.group(1) if found else None


@dataclass(frozen=True)
class BridgeState:
    """The bridge the tool expects, and the one in the game."""

    expected: str | None
    installed: str | None
    path: Path | None

    @property
    def current(self) -> bool:
        """Whether the game is running the build the tool was written for."""
        return self.expected is not None and self.installed == self.expected

    @property
    def description(self) -> str:
        """One line saying what is installed and what it means."""
        if self.path is None:
            return "no telemetry bridge is installed in the game"
        if self.current:
            return f"the telemetry bridge in the game is {self.installed}, the current one"
        return (
            f"the telemetry bridge in the game is {self.installed or 'older than 0.2.0'}, "
            f"the tool was written against {self.expected}. A log from that build "
            "does not carry everything the tool reads: install the current one, by "
            "dragging the zip in the project's own dist folder onto Content Manager"
        )


def state(install_root: Path) -> BridgeState:
    """What is installed in the game, against what the tool expects."""
    installed_path = install_root / "apps" / "python" / "actelemetry" / "actelemetry.py"
    return BridgeState(
        expected=_version_of(BUNDLE),
        installed=_version_of(installed_path) if installed_path.is_file() else None,
        path=installed_path if installed_path.is_file() else None,
    )
