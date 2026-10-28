"""The patch's own Lua app, and whether it is installed in the game.

The app applies the controls a program asks for to the car's controls, and
it lives in the game's own folder of Lua apps. The tool does not write
there: it says whether the app is installed, and where it has to be put.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: The name of the app's folder in the game's own Lua apps.
APP_NAME = "ACAutoTune"

#: Where the game's Lua apps live.
APPS_FOLDER = Path("apps") / "lua"

#: Where the patch puts an app that has stopped the game.
#:
#: The patch moves an app aside rather than let it stop the game again.
OFF_FOLDER = Path("apps") / "lua-off"

#: The folder in this project that holds the app the game runs.
SHIPPED_FOLDER = Path(__file__).resolve().parents[3] / "lua" / APP_NAME

_VERSION = re.compile(r"""^\s*VERSION\s*=\s*([0-9.]+)\s*$""", re.MULTILINE)


@dataclass(frozen=True)
class LuaState:
    """The app in the game, against the app this project ships."""

    expected: str | None
    installed: str | None
    path: Path | None
    moved_aside: bool = False

    @property
    def current(self) -> bool:
        """Whether the game is running the app this project ships."""
        return self.expected is not None and self.installed == self.expected

    @property
    def description(self) -> str:
        """One line saying what is installed and what it means."""
        if self.moved_aside:
            return (
                f"the app that drives the car was moved aside by the patch, which is what "
                f"the patch does with an app that has stopped the game; copy "
                f"{SHIPPED_FOLDER} to {APPS_FOLDER / APP_NAME} to put it back, and "
                f"`acautotune telemetry` says so once it is there"
            )
        if self.path is None:
            return (
                f"the app that drives the car is not installed in the game; copy "
                f"{SHIPPED_FOLDER} to {APPS_FOLDER / APP_NAME}, and `acautotune "
                f"telemetry` says so once it is there"
            )
        if self.current:
            return f"the app that drives the car in the game is {self.installed}, the current one"
        return (
            f"the app that drives the car in the game is {self.installed or 'older than 1.0'}, "
            f"the project ships {self.expected}"
        )


def _version_of(path: Path) -> str | None:
    """The version a manifest declares, or None when it declares none."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = _VERSION.search(text)
    return match.group(1) if match else None


def state(install_root: Path) -> LuaState:
    """The app in the game, against the app this project ships."""
    shipped = Path(__file__).resolve().parents[3] / "lua" / APP_NAME / "manifest.ini"
    installed = install_root / APPS_FOLDER / APP_NAME / "manifest.ini"
    if installed.is_file():
        return LuaState(
            expected=_version_of(shipped),
            installed=_version_of(installed),
            path=installed,
        )
    aside = install_root / OFF_FOLDER / APP_NAME / "manifest.ini"
    if aside.is_file():
        return LuaState(
            expected=_version_of(shipped),
            installed=_version_of(aside),
            path=aside,
            moved_aside=True,
        )
    return LuaState(
        expected=_version_of(shipped),
        installed=None,
        path=None,
    )
