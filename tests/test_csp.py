"""Tests for the patch's interface: the three structures and their names.

The layouts came from the patch's own description and were then checked
against a live session, where the fuel, the gear, the speed, the place on
the track and the four contact points landed on the fields they belong to.
These tests hold that layout in place.
"""

from __future__ import annotations

import struct

import pytest

from acautotune.reference.csp import (
    _CAR_FORMAT,
    _WHEEL_FORMAT,
    CAR_STATE_SIZE,
    CONTROLS_SIZE,
    Controls,
    _session_name,
    unpack_car,
)


def _state_bytes() -> bytes:
    """A state file with values placed at the offsets the patch uses."""
    data = bytearray(CAR_STATE_SIZE)
    struct.pack_into("<i", data, 0, 7)  # the packet number
    struct.pack_into("<5f", data, 4, 0.5, 0.0, 0.0, 0.1, 0.0)  # the pedals
    struct.pack_into("<f", data, 24, 30.0)  # the fuel
    struct.pack_into("<i", data, 28, 3)  # the gear
    struct.pack_into("<2f", data, 32, 5000.0, 120.0)  # the engine and the speed
    struct.pack_into("<3f", data, 64, 1.0, 0.0, 0.0)  # where the car points
    struct.pack_into("<3f", data, 76, 0.0, 1.0, 0.0)  # which way is up
    struct.pack_into("<3f", data, 88, 24.0, 5.3, 206.8)  # where the car is
    struct.pack_into("<f", data, 224, 5840.0)  # the load on the first wheel
    struct.pack_into("<f", data, 244, 80.0)  # the temperature of that tyre
    struct.pack_into("<I", data, 640, 71500)  # the time of the lap
    struct.pack_into("<f", data, 656, 0.85369)  # the place on the track
    struct.pack_into("<I", data, 668, 15)  # the wheels on a surface
    return bytes(data)


def test_the_controls_are_the_size_the_patch_maps() -> None:
    assert len(Controls().pack()) == CONTROLS_SIZE


def test_the_clutch_flags_sit_before_the_teleport_position() -> None:
    """The patch reads the three clutch flags at offsets 41 to 43."""
    packed = Controls(autoclutch_on_start=False, autoclutch_on_change=True).pack()

    assert packed[41] == 0
    assert packed[42] == 1
    assert packed[43] == 0


def test_the_shift_flag_sits_after_the_teleport_direction() -> None:
    packed = Controls(autoshift_active=True).pack()

    assert packed[68] == 1


def test_the_car_state_is_the_size_the_patch_maps() -> None:
    assert struct.calcsize(_CAR_FORMAT) == CAR_STATE_SIZE


def test_one_wheel_is_thirty_numbers() -> None:
    assert struct.calcsize(_WHEEL_FORMAT) == 120


def test_the_car_state_carries_the_fields_where_the_patch_puts_them() -> None:
    state = unpack_car(_state_bytes())

    assert state.packet_id == 7
    assert state.gas == pytest.approx(0.5)
    assert state.steer == pytest.approx(0.1)
    assert state.fuel == pytest.approx(30.0)
    assert state.gear == 3
    assert state.rpm == pytest.approx(5000.0)
    assert state.speed_kmh == pytest.approx(120.0)
    assert state.look == pytest.approx((1.0, 0.0, 0.0))
    assert state.up == pytest.approx((0.0, 1.0, 0.0))
    assert state.position == pytest.approx((24.0, 5.3, 206.8))
    assert state.wheels[0].load == pytest.approx(5840.0)
    assert state.wheels[0].core_temperature == pytest.approx(80.0)
    assert state.lap_time_ms == 71500
    assert state.spline_position == pytest.approx(0.85369)
    assert state.wheels_valid_surface == 15


def test_the_session_file_is_one_for_the_whole_session() -> None:
    """It has no car number: it is the session that is controlled."""
    assert _session_name("v0").endswith("CustomAI.SimState.v0")
    assert _session_name("v1").endswith("CustomAI.SimState.v1")
