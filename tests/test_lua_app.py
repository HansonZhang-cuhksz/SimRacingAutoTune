"""The Lua app the project ships, run against a stand-in for the game.

The app is the only part of the project that runs inside the game, where a
mistake in it is a car that stands still and a stint that is lost.

The stand-in here is the game's own API. The app is the real file, run on
the same Lua engine the game embeds, and the stand-in answers the way the
patch's own description says it answers. What is under test is the app's own
decisions: when to hand the car over, when to leave it alone, what to do
with a change of the setup, and what to do when one of those fails.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("lupa", reason="the Lua runtime is not installed")

from lupa.luajit21 import LuaRuntime  # noqa: E402

APP = Path(__file__).resolve().parent.parent / "lua" / "ACAutoTune" / "ACAutoTune.lua"


class Game:
    """A stand-in for the game's own API."""

    def __init__(self) -> None:
        self.storage: dict[str, object] = {}
        self.log: list[str] = []
        self.autopilot: list[bool] = []
        self.spinners: dict[str, float] = {}
        self.spinner_readback: float | None = None
        self.car_ai_controlled = False
        self.setup_editable = True
        self.setup_fails = False
        self.clock = 1000.0

    def get_car(self, index: int):
        """The car the app asks for."""
        if self.car_ai_controlled:
            return {
                "isAIControlled": True,
                "isUserControlled": False,
                "isInPit": False,
                "speedKmh": 120.0,
                "gear": 4,
            }
        return {
            "isAIControlled": False,
            "isUserControlled": True,
            "isInPit": False,
            "speedKmh": 0.0,
            "gear": 1,
        }

    def set_autopilot(self, active: bool) -> None:
        """The patch's switch of the game's autopilot."""
        self.autopilot.append(active)
        self.car_ai_controlled = True

    def set_spinner(self, name: str, value: float) -> bool:
        """The game giving one adjustment a value."""
        if self.setup_fails:
            raise RuntimeError("the setup API is not there")
        self.spinners[name] = value
        return True

    def get_spinner(self, name: str, fallback: float = 0.0) -> float:
        """The value one adjustment has."""
        if self.spinner_readback is not None:
            return self.spinner_readback
        return self.spinners.get(name, fallback)

    def load(self, key: str):
        """The shared storage."""
        return self.storage.get(key)

    def store(self, key: str, value) -> None:
        """The shared storage."""
        self.storage[key] = value


def _app(game: Game):
    """The app, loaded, with the game standing in for the game's API."""
    lua = LuaRuntime(unpack_returned_tuples=True)
    globals_ = lua.globals()
    globals_.ac = lua.table_from(
        {
            "load": game.load,
            "store": game.store,
            "getCar": game.get_car,
            "log": game.log.append,
            "isSetupAvailableToEdit": lambda: game.setup_editable,
            "setSetupSpinnerValue": game.set_spinner,
            "getSetupSpinnerValue": game.get_spinner,
        }
    )
    globals_.physics = lua.table_from({"setCarAutopilot": game.set_autopilot})
    globals_.os = lua.table_from({"time": lambda: game.clock})
    # The patch hands the app a table to put its callbacks in.
    globals_.script = lua.table_from({})
    lua.execute(APP.read_text(encoding="utf-8"))
    return lua.globals().script


def test_the_app_parses_as_lua() -> None:
    """A mistake in the app's syntax is a car that does not drive."""
    from luaparser import ast

    tree = ast.parse(APP.read_text(encoding="utf-8"))

    assert tree is not None


def test_the_car_is_handed_over_when_the_game_is_not_driving_it() -> None:
    game = Game()
    script = _app(game)

    script.simUpdate(0.02)

    assert game.autopilot == [True]


def test_a_car_the_game_already_drives_is_left_alone() -> None:
    game = Game()
    game.car_ai_controlled = True
    script = _app(game)

    script.simUpdate(0.02)

    assert game.autopilot == []


def test_the_car_is_handed_over_again_when_the_session_starts_again() -> None:
    """Each round of the loop runs in a session of its own, so the car comes
    back under the driver's control and has to be handed over again."""
    game = Game()
    script = _app(game)

    script.simUpdate(0.02)
    game.car_ai_controlled = False
    game.clock += 2.0
    script.simUpdate(0.02)

    assert game.autopilot == [True, True]


def test_the_switch_is_not_made_more_than_once_a_second() -> None:
    """The switch invalidates the lap it is made in."""
    game = Game()
    script = _app(game)

    script.simUpdate(0.02)
    game.car_ai_controlled = False
    game.clock += 0.1
    script.simUpdate(0.02)

    assert game.autopilot == [True]


def test_a_change_of_the_setup_is_made_when_the_program_asks_for_it() -> None:
    game = Game()
    script = _app(game)
    game.storage["acautotune.setup.key"] = "ARB_FRONT"
    game.storage["acautotune.setup.value"] = 4.0
    game.storage["acautotune.setup.request"] = 1.0

    script.simUpdate(0.02)

    assert game.spinners["ARB_FRONT"] == 4.0
    assert game.storage["acautotune.setup.result"] == "ok"
    assert game.storage["acautotune.setup.done"] == 1.0


def test_a_change_is_not_made_twice() -> None:
    game = Game()
    script = _app(game)
    game.storage["acautotune.setup.key"] = "ARB_FRONT"
    game.storage["acautotune.setup.value"] = 4.0
    game.storage["acautotune.setup.request"] = 1.0

    script.simUpdate(0.02)
    game.clock += 2.0
    script.simUpdate(0.02)

    assert len(game.spinners) == 1


def test_a_change_that_did_not_take_is_reported() -> None:
    """The value the car has afterwards is the one that counts."""
    game = Game()
    script = _app(game)
    game.storage["acautotune.setup.key"] = "ARB_FRONT"
    game.storage["acautotune.setup.value"] = 4.0
    game.storage["acautotune.setup.request"] = 1.0
    # The game takes the value and gives a different one back.
    game.spinner_readback = 3

    script.simUpdate(0.02)

    assert game.storage["acautotune.setup.result"] == "the value did not take"


def test_a_setup_that_cannot_be_edited_now_is_reported() -> None:
    game = Game()
    script = _app(game)
    game.setup_editable = False
    game.storage["acautotune.setup.key"] = "ARB_FRONT"
    game.storage["acautotune.setup.value"] = 4.0
    game.storage["acautotune.setup.request"] = 1.0

    script.simUpdate(0.02)

    assert game.storage["acautotune.setup.result"] == "the setup cannot be edited now"
    assert game.spinners == {}


def test_a_failure_in_the_setup_leaves_the_car_driving() -> None:
    """The two duties are guarded apart, so a failure in one of them does not
    take the other with it."""
    game = Game()
    script = _app(game)
    game.setup_fails = True
    game.storage["acautotune.setup.key"] = "ARB_FRONT"
    game.storage["acautotune.setup.value"] = 4.0
    game.storage["acautotune.setup.request"] = 1.0

    script.simUpdate(0.02)
    game.clock += 2.0
    script.simUpdate(0.02)

    assert game.autopilot, "the car was handed over despite the failure in the setup"
    assert any("the change of the setup was not made" in line for line in game.log)


def test_the_app_says_what_the_game_made_of_it() -> None:
    game = Game()
    script = _app(game)

    script.simUpdate(0.02)

    assert any("ACAutoTune: car 0" in line for line in game.log)
