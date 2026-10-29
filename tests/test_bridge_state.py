"""Tests for the bridge state check.

The bridge is installed by the user, so the tool has to be able to say
whether the build in the game is the one it was written for.
"""

from __future__ import annotations

from pathlib import Path

from acautotune.telemetry.bridge import BUNDLE, state

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
HAS_INSTALL = (AC_ROOT / "content" / "cars").is_dir()


def test_the_bundle_declares_a_version() -> None:
    assert BUNDLE.is_file()
    installed = state(AC_ROOT)
    assert installed.expected is not None


def test_the_installed_build_is_compared_with_the_bundle() -> None:
    installed = state(AC_ROOT)

    assert installed.current == (installed.installed == installed.expected)
    if installed.current:
        assert "current" in installed.description
    else:
        # The reason names the way out: a build that is not the one the tool was
        # written for is installed by dragging a zip onto Content Manager.
        assert "does not carry everything the tool reads" in installed.description
        assert "Content Manager" in installed.description


def test_a_missing_install_is_reported_rather_than_assumed() -> None:
    installed = state(Path("C:/nowhere"))

    assert installed.path is None
    assert installed.current is False
    assert "no telemetry bridge" in installed.description
