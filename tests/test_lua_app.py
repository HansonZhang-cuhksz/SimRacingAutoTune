"""The Lua app the project ships has to be valid Lua.

The app runs inside the game, where a mistake in it is a car that stands
still and a stint that is lost. Nothing else in the project can see that,
so the app is parsed here, and the parser is a development dependency rather
than part of the program.
"""

from __future__ import annotations

from pathlib import Path

import pytest

luaparser = pytest.importorskip("luaparser", reason="the Lua parser is not installed")

from luaparser import ast  # noqa: E402

APP = Path(__file__).resolve().parent.parent / "lua" / "ACAutoTune" / "ACAutoTune.lua"


def test_the_app_parses_as_lua() -> None:
    """A mistake in the app's syntax is a car that does not drive."""
    source = APP.read_text(encoding="utf-8")

    tree = ast.parse(source)

    assert tree is not None


def test_the_app_keeps_its_calls_into_the_guarded_duties() -> None:
    """The app's two duties are guarded apart, so a failure in one of them
    leaves the other working."""
    source = APP.read_text(encoding="utf-8")

    assert "pcall(apply)" in source
    assert "pcall(applySetup)" in source
    assert "setupBroken" in source
