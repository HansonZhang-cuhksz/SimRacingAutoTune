"""Tests for the bridge's reading of the patch's own functions.

The patch adds about two hundred functions to the game's API, and they do
not all take the same arguments. The bridge works the call out at run time
and keeps the one that answers, so these tests give it functions with
different arguments and check which call it settles on.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

BRIDGE = Path(__file__).resolve().parent.parent / "bridge" / "actelemetry" / "actelemetry.py"


def _load_bridge() -> ModuleType:
    """The bridge, loaded the way the game loads it."""
    from acautotune.telemetry.bridge_check import _modules

    ac_module, acsys_module = _modules()
    previous = {name: sys.modules.get(name) for name in ("ac", "acsys")}
    sys.modules["ac"] = ac_module
    sys.modules["acsys"] = acsys_module
    try:
        spec = importlib.util.spec_from_file_location("actelemetry_under_test", BRIDGE)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for name, old in previous.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


@pytest.fixture(scope="module")
def bridge() -> ModuleType:
    return _load_bridge()


def test_a_function_that_wants_the_corner_is_called_with_the_corner(
    bridge: ModuleType,
) -> None:
    def damper(corner: int) -> float:
        return 0.01 * corner

    template, count = bridge._discover(damper, "wheel")

    assert template == "corner"
    assert count == 1


def test_a_function_that_wants_the_car_and_the_corner_is_called_with_both(
    bridge: ModuleType,
) -> None:
    def temperature(car: int, wheel: int) -> float:
        return 80.0 + wheel

    template, count = bridge._discover(temperature, "wheel")

    assert template == "car_corner"
    assert count == 1


def test_a_function_that_wants_the_car_is_called_with_the_car(bridge: ModuleType) -> None:
    def physics(car: int) -> bool:
        return True

    template, count = bridge._discover(physics, "car")

    assert template == "car"
    assert count == 1


def test_a_function_that_wants_nothing_is_called_with_nothing(bridge: ModuleType) -> None:
    def drag() -> float:
        return 0.4

    template, count = bridge._discover(drag, "car")

    assert template == "none"
    assert count == 1


def test_a_function_that_answers_nothing_is_not_used(bridge: ModuleType) -> None:
    def silent(car: int) -> None:
        return None

    template, count = bridge._discover(silent, "car")

    assert template is None
    assert count == 0


def test_the_plan_carries_the_patch_functions_with_their_call(bridge: ModuleType) -> None:
    """Every patch function in the plan says how it is to be called."""
    plan = bridge._build_plan()
    patched = [(label, template) for label, _reader, _kind, _count, template in plan]

    assert ("damper_travel", "corner") in patched
    assert ("tyre_carcass_temp", "car_corner") in patched
    assert ("aero_speed", "none") in patched
    assert ("extended_physics", "car") in patched


def test_the_patch_functions_get_a_column_for_each_corner(bridge: ModuleType) -> None:
    plan = bridge._build_plan()
    columns = bridge._build_columns(plan)

    assert "damper_travel_FL" in columns
    assert "damper_travel_RR" in columns
    assert "extended_physics" in columns
