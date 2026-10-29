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
        self.start_pressed = 0
        self.car_in_pit = False
        self.car_speed = 0.0

    def get_car(self, index: int):
        """The car the app asks for.

        Whether the car is in the pits and how fast it is going are the
        game's own answers, and they do not change when the app hands the car
        over to the autopilot: a car handed over in the pits is still in the
        pits.
        """
        if self.car_ai_controlled:
            speed = self.car_speed
            if speed <= 0.0 and not self.car_in_pit:
                # A car the game drives on the track is moving; a car that is
                # still in its pit box is standing still.
                speed = 120.0
            return {
                "isAIControlled": True,
                "isUserControlled": False,
                "isInPit": self.car_in_pit,
                "speedKmh": speed,
                "gear": 4,
            }
        return {
            "isAIControlled": False,
            "isUserControlled": True,
            "isInPit": self.car_in_pit,
            "speedKmh": self.car_speed,
            "gear": 1,
        }

    def try_to_start(self, instant: bool = False) -> bool:
        """The game pressing the Start button of the pits menu."""
        self.start_pressed += 1
        self.car_in_pit = False
        self.car_speed = 30.0
        return True

    def set_autopilot(self, active: bool) -> None:
        """The patch's switch of the game's autopilot."""
        self.autopilot.append(active)
        self.car_ai_controlled = True

    def set_spinner(self, name: str, value: float) -> bool:
        """The game giving one adjustment a value."""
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

    def spinner_list(self, lua):
        """The adjustments the setup screen offers."""
        entries = []
        for name, value in self.spinners.items():
            entries.append(
                lua.table_from(
                    {
                        "name": name,
                        "value": value,
                        "min": 0,
                        "max": 15,
                        "step": 1,
                        "showClicksMode": 2,
                    }
                )
            )
        return lua.table_from(entries)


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
            "getSetupSpinners": lambda: game.spinner_list(lua),
            "tryToStart": game.try_to_start,
        }
    )
    globals_.physics = lua.table_from({"setCarAutopilot": game.set_autopilot})
    globals_.os = lua.table_from({"time": lambda: game.clock})
    # The patch hands the app a table to put its callbacks in.
    globals_.script = lua.table_from({})
    if game.setup_fails:
        # The game's own API failing is a Lua error, and a Lua error is what
        # the app's guard is there for.
        lua.execute(
            "function failing_setter(name, value) error('the setup API is not there') end"
        )
        globals_.ac["setSetupSpinnerValue"] = lua.globals().failing_setter
    lua.execute(APP.read_text(encoding="utf-8"))
    return lua.globals().script


def test_the_app_parses_as_lua() -> None:
    """A mistake in the app's syntax is a car that does not drive."""
    from luaparser import ast

    tree = ast.parse(APP.read_text(encoding="utf-8"))

    assert tree is not None


def test_the_start_button_is_pressed_for_a_car_standing_in_the_pits() -> None:
    """The game waits for the Start button of the pits menu before the car is
    let out, and the app is inside the game, so the app presses it.

    Measured on this machine: the session ran and the clock ran on, the car
    stood in its pit box with the engine turning and the brakes on, and no lap
    was ever counted.
    """
    game = Game()
    game.car_in_pit = True
    script = _app(game)

    script.simUpdate(0.02)
    assert game.start_pressed == 0, "not on the first sight: the car may be settling"

    game.clock += 2.0
    script.simUpdate(0.02)
    assert game.start_pressed == 0, "not before it has stood still for its while"

    game.clock += 2.0
    script.simUpdate(0.02)
    assert game.start_pressed == 1, "the Start button is pressed once"
    assert any("Start button" in line for line in game.log)


def test_the_start_button_is_pressed_only_once_for_a_session() -> None:
    """A session that is let out is not let out again."""
    game = Game()
    game.car_in_pit = True
    script = _app(game)

    for _ in range(6):
        game.clock += 2.0
        script.simUpdate(0.02)

    assert game.start_pressed == 1


def test_a_car_that_is_driving_is_not_started_again() -> None:
    """Once the car is moving, the session is running and there is nothing to
    press."""
    game = Game()
    game.car_in_pit = True
    script = _app(game)

    for _ in range(6):
        game.clock += 2.0
        script.simUpdate(0.02)

    # The car is out of the pits and moving, so a later session that leaves it
    # in the pits is a new session and gets its own press.
    game.car_in_pit = True
    game.car_speed = 0.0
    for _ in range(4):
        game.clock += 2.0
        script.simUpdate(0.02)

    assert game.start_pressed == 2


def test_a_car_out_of_the_pits_is_never_started() -> None:
    """A car that is not in the pits is not waiting for a button."""
    game = Game()
    script = _app(game)

    for _ in range(6):
        game.clock += 2.0
        script.simUpdate(0.02)

    assert game.start_pressed == 0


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


def test_a_request_with_a_new_number_is_made_even_when_it_is_lower() -> None:
    """The program numbers its requests as it likes, so a new number is a new
    request however it compares with the last one."""
    game = Game()
    script = _app(game)
    game.storage["acautotune.setup.key"] = "ARB_FRONT"
    game.storage["acautotune.setup.value"] = 4.0
    game.storage["acautotune.setup.request"] = 1.0

    script.simUpdate(0.02)
    game.spinners.clear()
    game.storage["acautotune.setup.value"] = 2.0
    game.storage["acautotune.setup.request"] = 2.0
    game.clock += 2.0
    script.simUpdate(0.02)

    assert game.spinners["ARB_FRONT"] == 2.0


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
    game.setup_fails = True
    script = _app(game)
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


def test_a_refused_change_says_what_the_game_has() -> None:
    """A refusal the driver can act on names the adjustment and its range."""
    game = Game()
    script = _app(game)
    game.storage["acautotune.setup.key"] = "ARB_FRONT"
    game.storage["acautotune.setup.value"] = 4.0
    game.storage["acautotune.setup.request"] = 1.0
    game.setup_editable = False

    script.simUpdate(0.02)

    assert any("the game has no adjustment named ARB_FRONT" in line for line in game.log)


def test_a_change_says_the_range_the_game_has() -> None:
    game = Game()
    script = _app(game)
    game.storage["acautotune.setup.key"] = "ARB_FRONT"
    game.storage["acautotune.setup.value"] = 4.0
    game.storage["acautotune.setup.request"] = 1.0

    script.simUpdate(0.02)

    assert any("the game has ARB_FRONT at 4" in line for line in game.log)


def test_a_word_from_a_program_that_is_still_there_keeps_the_car_driving() -> None:
    """An app loaded again in the middle of a stint reads a fresh word.

    Measured on this machine: the app was loaded again during a stint, read
    the "not driving" the run before had left in the patch's storage, and
    parked a car that was being driven at a hundred kilometres an hour. The car
    coasted to a stop and the session counted nothing more.
    """
    game = Game()
    game.clock = 1000.0
    game.storage["acautotune.drive.active"] = 1.0
    game.storage["acautotune.drive.written_at"] = 998.0
    script = _app(game)

    script.simUpdate(0.02)

    assert game.autopilot == [True]
    assert not any("handed back" in line for line in game.log)


def test_a_word_from_a_program_that_has_gone_parks_the_car() -> None:
    """A program that is killed stops writing, and the car stops with it."""
    game = Game()
    game.clock = 1000.0
    game.storage["acautotune.drive.active"] = 1.0
    game.storage["acautotune.drive.written_at"] = 900.0
    script = _app(game)

    script.simUpdate(0.02)

    assert game.autopilot == [], "a car nobody is watching is not handed over"
    assert any("handed back" in line and "has stopped" in line for line in game.log)


def test_the_reason_the_car_was_handed_back_is_written_down() -> None:
    """A driver reading that the car stopped needs to know which of the two."""
    game = Game()
    game.storage["acautotune.drive.active"] = 0.0
    script = _app(game)

    script.simUpdate(0.02)

    assert any(
        "handed back" in line and "said it had finished" in line for line in game.log
    )


def test_a_word_with_no_time_on_it_is_taken_as_it_is() -> None:
    """A program that does not say when it wrote is judged by what it wrote.

    The two sides ship together, but a word with no time is what every run
    before this one wrote, and it is not a reason to stop a car.
    """
    game = Game()
    game.storage["acautotune.drive.active"] = 1.0
    script = _app(game)

    script.simUpdate(0.02)

    assert game.autopilot == [True]
