"""The Custom Shaders Patch's custom-AI interface.

The patch lets an external program drive a car. The program creates a
shared memory file of controls, the patch swaps that car's controller for
one fed from the file, and the patch publishes the car's state back. A
third file controls the session itself: pause it, restart it, run it
faster or slower.

This module is the whole of that interface: the layouts of the three
structures, and the functions that open, read and write them. Nothing
here knows what a setup is, or what a lap time means; it is the wiring.

The layouts are the patch's, not ours. The offset of every field is the
offset the patch writes, and the sizes are the sizes the patch maps. The
controls file is created by us, at exactly the size the patch expects, or
the patch will not read it.

Everything here is Windows-only: the shared memory is a named file
mapping in the local session, which is what the patch creates.
"""

from __future__ import annotations

import ctypes
import struct
from ctypes import wintypes
from dataclasses import dataclass

#: The namespace the patch's mappings live in.
NAMESPACE = "Local"

#: The prefix of every mapping the patch uses.
PREFIX = "AcTools.CSP.NewBehaviour.CustomAI"

#: The size of the controls structure, which the patch maps and reads.
CONTROLS_SIZE = 72

#: The size of the car state structure, which the patch maps and writes.
CAR_STATE_SIZE = 672

#: The size of the session control structure.
SIM_STATE_SIZE = 16

_FILE_MAP_ALL_ACCESS = 0xF001F
_PAGE_READWRITE = 0x04
_MAP_ALL_ACCESS = 0xF001F
_MAP_READ = 0x04
_MAP_WRITE = 0x01
_INVALID_HANDLE_VALUE = -1

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_kernel32.CreateFileMappingW.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPCWSTR,
]
_kernel32.CreateFileMappingW.restype = wintypes.HANDLE

_kernel32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.OpenFileMappingW.restype = wintypes.HANDLE

_kernel32.MapViewOfFile.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.c_size_t,
]
_kernel32.MapViewOfFile.restype = ctypes.c_void_p

_kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
_kernel32.UnmapViewOfFile.restype = wintypes.BOOL

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


class CspError(RuntimeError):
    """Raised when the patch's shared memory cannot be reached."""


def _mapping_name(kind: str, index: int) -> str:
    """The full name of one of the patch's mappings."""
    return f"{NAMESPACE}\\{PREFIX}.{kind}{index}.v0"


@dataclass(frozen=True)
class WheelState:
    """What the patch knows about one wheel."""

    position: tuple[float, float, float]
    contact_point: tuple[float, float, float]
    contact_normal: tuple[float, float, float]
    look: tuple[float, float, float]
    side: tuple[float, float, float]
    velocity: tuple[float, float, float]
    slip_ratio: float
    load: float
    pressure: float
    angular_velocity: float
    wear: float
    dirty_level: float
    core_temperature: float
    camber_rad: float
    disc_temperature: float
    slip: float
    slip_angle_deg: float
    nd_slip: float


@dataclass(frozen=True)
class CarState:
    """What the patch knows about one car."""

    packet_id: int
    gas: float
    brake: float
    clutch: float
    steer: float
    handbrake: float
    fuel: float
    gear: int
    rpm: float
    speed_kmh: float
    velocity: tuple[float, float, float]
    acc_g: tuple[float, float, float]
    look: tuple[float, float, float]
    up: tuple[float, float, float]
    position: tuple[float, float, float]
    local_velocity: tuple[float, float, float]
    local_angular_velocity: tuple[float, float, float]
    cg_height: float
    car_damage: float
    wheels: tuple[WheelState, ...]
    turbo_boost: float
    final_ff: float
    pit_limiter: bool
    abs_in_action: bool
    traction_control_in_action: bool
    lap_time_ms: int
    best_lap_time_ms: int
    drivetrain_torque: float
    spline_position: float
    collision_depth: float
    collision_counter: int
    wheels_valid_surface: int


@dataclass(frozen=True)
class Controls:
    """What the program tells the car to do.

    The values are the ones the patch reads at 333 Hz, so they are written
    every time the program has something to say, and left alone in
    between.
    """

    gas: float = 0.0
    brake: float = 0.0
    clutch: float = 0.0
    steer: float = 0.0
    handbrake: float = 0.0
    gear_up: bool = False
    gear_dn: bool = False
    autoclutch_on_start: bool = True
    autoclutch_on_change: bool = True
    autoblip_active: bool = False
    abs_up: bool = False
    abs_dn: bool = False
    tc_up: bool = False
    tc_dn: bool = False
    engine_brake_up: bool = False
    engine_brake_dn: bool = False
    brake_balance_up: bool = False
    brake_balance_dn: bool = False
    turbo_up: bool = False
    turbo_dn: bool = False
    drs: bool = False
    kers: bool = False

    def pack(self) -> bytes:
        """The structure as the patch expects it.

        The order of the flags is the patch's, not the dataclass's: the
        patch reads them positionally, and a flag in the wrong place is a
        flag the patch never sees.
        """
        return struct.pack(
            "<5f21?3x3f3f3?1x",
            self.gas,
            self.brake,
            self.clutch,
            self.steer,
            self.handbrake,
            self.gear_up,
            self.gear_dn,
            self.drs,
            self.kers,
            self.brake_balance_up,
            self.brake_balance_dn,
            self.abs_up,
            self.abs_dn,
            self.tc_up,
            self.tc_dn,
            self.turbo_up,
            self.turbo_dn,
            self.engine_brake_up,
            self.engine_brake_dn,
            False,  # mguk delivery up
            False,  # mguk delivery down
            False,  # mguk recovery up
            False,  # mguk recovery down
            0,  # mguh mode
            False,  # headlights
            0,  # teleport to
            0.0,
            0.0,
            0.0,  # teleport position
            0.0,
            0.0,
            0.0,  # teleport direction
            self.autoclutch_on_start,
            self.autoclutch_on_change,
            self.autoblip_active,
        )


_WHEEL_FORMAT = "<6f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f"
_CAR_FORMAT = "<i7f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3f3fIIfIfI4x"


def _unpack_wheel(data: bytes) -> WheelState:
    values = struct.unpack(_WHEEL_FORMAT, data)
    return WheelState(
        position=values[0:3],
        contact_point=values[3:6],
        contact_normal=values[6:9],
        look=values[9:12],
        side=values[12:15],
        velocity=values[15:18],
        slip_ratio=values[18],
        load=values[19],
        pressure=values[20],
        angular_velocity=values[21],
        wear=values[22],
        dirty_level=values[23],
        core_temperature=values[24],
        camber_rad=values[25],
        disc_temperature=values[26],
        slip=values[27],
        slip_angle_deg=values[28],
        nd_slip=values[29],
    )


def unpack_car(data: bytes) -> CarState:
    """The car state as the patch writes it."""
    values = struct.unpack(_CAR_FORMAT, data[: struct.calcsize(_CAR_FORMAT)])
    wheels = tuple(
        _unpack_wheel(values[42 + index * 30 : 42 + (index + 1) * 30]) for index in range(4)
    )
    return CarState(
        packet_id=values[0],
        gas=values[1],
        brake=values[2],
        clutch=values[3],
        steer=values[4],
        handbrake=values[5],
        fuel=values[6],
        gear=values[7],
        rpm=values[8],
        speed_kmh=values[9],
        velocity=values[10:13],
        acc_g=values[13:16],
        look=values[16:19],
        up=values[19:22],
        position=values[22:25],
        local_velocity=values[25:28],
        local_angular_velocity=values[28:31],
        cg_height=values[31],
        car_damage=values[32],
        wheels=wheels,
        turbo_boost=values[166],
        final_ff=values[167],
        pit_limiter=bool(values[168]),
        abs_in_action=bool(values[169]),
        traction_control_in_action=bool(values[170]),
        lap_time_ms=values[171],
        best_lap_time_ms=values[172],
        drivetrain_torque=values[173],
        spline_position=values[174],
        collision_depth=values[175],
        collision_counter=values[176],
        wheels_valid_surface=values[177],
    )


class Mapping:
    """One of the patch's shared memory files."""

    def __init__(self, name: str, size: int, create: bool) -> None:
        self.name = name
        self.size = size
        self._handle = None
        self._view = None
        if create:
            self._handle = _kernel32.CreateFileMappingW(
                _INVALID_HANDLE_VALUE, None, _PAGE_READWRITE, 0, size, name
            )
        else:
            self._handle = _kernel32.OpenFileMappingW(_FILE_MAP_ALL_ACCESS, False, name)
        if not self._handle:
            error = ctypes.get_last_error()
            raise CspError(f"cannot open the shared memory {name!r} (error {error})")
        self._view = _kernel32.MapViewOfFile(
            self._handle, _MAP_ALL_ACCESS, 0, 0, size
        )
        if not self._view:
            _kernel32.CloseHandle(self._handle)
            self._handle = None
            raise CspError(f"cannot map the shared memory {name!r}")

    def read(self) -> bytes:
        """The whole mapping as bytes."""
        return ctypes.string_at(self._view, self.size)

    def write(self, data: bytes) -> None:
        """Replace the whole mapping."""
        if len(data) > self.size:
            raise CspError(f"{len(data)} bytes will not fit in {self.size}")
        ctypes.memmove(self._view, data, len(data))

    def close(self) -> None:
        if self._view:
            _kernel32.UnmapViewOfFile(self._view)
            self._view = None
        if self._handle:
            _kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self) -> Mapping:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class CarControls:
    """The controls of one car, and the state of it.

    Creating this creates the controls file, which is how the patch is told
    that a program wants to drive this car. The patch then creates the
    state file, and from that moment the car is ours.
    """

    def __init__(self, index: int = 0) -> None:
        self.index = index
        self._controls = Mapping(_mapping_name("CarControls", index), CONTROLS_SIZE, True)
        self._state: Mapping | None = None
        self._sim: Mapping | None = None

    @property
    def connected(self) -> bool:
        """Whether the patch has taken the car over."""
        return self._state is not None

    def attach(self) -> bool:
        """Look for the state file the patch creates, and connect to it.

        Returns whether it is there. The patch creates it a moment after
        the controls file appears, so this is worth calling again.
        """
        if self._state is not None:
            return True
        name = _mapping_name("Car", self.index)
        try:
            self._state = Mapping(name, CAR_STATE_SIZE, False)
        except CspError:
            return False
        return True

    def state(self) -> CarState | None:
        """The car's state, or None while the patch has not taken over."""
        if self._state is None:
            return None
        return unpack_car(self._state.read())

    def apply(self, controls: Controls) -> None:
        """Tell the car what to do."""
        self._controls.write(controls.pack())

    def set_session(self, pause: bool = False, restart: bool = False,
                    time_scale: float = 1.0, disable_collisions: bool = False) -> None:
        """Control the session the car is in.

        `restart` asks for the session to start again, which is how a lap
        can be repeated without a human pressing anything.
        """
        if self._sim is None:
            self._sim = Mapping(_mapping_name("SimState", 0), SIM_STATE_SIZE, True)
        self._sim.write(
            struct.pack("<4Bf", int(pause), int(restart), int(disable_collisions), 0, time_scale)
        )

    def close(self) -> None:
        for mapping in (self._state, self._sim, self._controls):
            if mapping is not None:
                mapping.close()
        self._state = None
        self._sim = None
        self._controls = None

    def __enter__(self) -> CarControls:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
