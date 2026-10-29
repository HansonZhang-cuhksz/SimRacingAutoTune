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

The controls file has to exist before the session starts: the patch looks
for it when the cars of the session are set up, and a request that arrives
after the session is running is not seen.

Everything here is Windows-only: the shared memory is a named file
mapping in the local session, which is what the patch creates.
"""

from __future__ import annotations

import ctypes
import struct
import time
from ctypes import wintypes
from dataclasses import dataclass

from . import channel

#: The namespace the patch's mappings live in.
NAMESPACE = "Local"

#: How long a request to restart the session is left in place before it is
#: taken back, in seconds.
#:
#: The patch reads this control as part of the session's own update, which
#: happens every frame. A request left in place is therefore a request acted
#: on again and again: measured on this machine as a game window that reloads
#: over and over with no progress, which looks exactly like somebody clicking
#: restart in the game's own menu.
#:
#: Long enough to be read: nine frames at sixty a second, three at twenty, so
#: a game that is loading slowly still sees it. Short enough that the patch
#: cannot ask for a second restart in a later second -- several reads inside
#: one moment all ask for the same restart, and the game ignores a restart
#: while it is already restarting.
RESTART_DWELL_S = 0.15

#: The prefix of every mapping the patch uses.
PREFIX = "AcTools.CSP.NewBehaviour.CustomAI"

#: The size of the controls structure, which the patch maps and reads.
CONTROLS_SIZE = 72

#: The size of the car state structure, which the patch maps and writes.
CAR_STATE_SIZE = 672

#: The size of the session control structure, without the time scale.
SIM_STATE_SIZE = 4

#: The size of the session control structure that carries the time scale.
SIM_STATE_V1_SIZE = 8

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


def _session_name(version: str) -> str:
    """The full name of the patch's session control mapping.

    The session control has no car number: it is one file for the whole
    session, and it comes in two versions. The first carries the pause,
    the restart and the collision switch, and the second adds the speed at
    which time passes.
    """
    return f"{NAMESPACE}\\{PREFIX}.SimState.{version}"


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
class PublicState:
    """What the patch publishes about a car while a session is running.

    The patch writes this for every car of the session, whether or not a
    program has taken any of them over, so it is the state a driver can rely
    on: the place on the racing line, the speed, the direction the car points
    and where it is.
    """

    packet_id: int
    steer: float
    rpm: float
    spline_position: float
    speed_kmh: float
    velocity: tuple[float, float, float]
    acc_g: tuple[float, float, float]
    look: tuple[float, float, float]
    up: tuple[float, float, float]
    position: tuple[float, float, float]
    car_damage: tuple[float, ...]
    is_braking: bool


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
    autoshift_active: bool = True

    def pack(self) -> bytes:
        """The structure as the patch expects it.

        The order of the flags is the patch's, not the dataclass's: the
        patch reads them positionally, and a flag in the wrong place is a
        flag the patch never sees.

        The three clutch flags sit at offsets 41 to 43, before the teleport
        position, and the shift flag sits after the teleport direction.
        """
        return struct.pack(
            "<5f21?3?3f3f?3x",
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
            self.autoclutch_on_start,
            self.autoclutch_on_change,
            self.autoblip_active,
            0.0,
            0.0,
            0.0,  # teleport position
            0.0,
            0.0,
            0.0,  # teleport direction
            self.autoshift_active,
        )


#: One wheel: six directions of three numbers each, then twelve numbers.
_WHEEL_FORMAT = "<18f12f"

#: The whole car: the head, four wheels, and the tail.
#:
#: The layout was checked against a live session: the speed, the place on
#: the track, the gear, the fuel, the direction the car points and the four
#: contact points all landed on the fields they belong to. The car holds
#: five numbers of damage, not one, and the wheels start after them.
_CAR_FORMAT = "<i5ffi2f21f1f5f120f2f3?x2I4f2I"

#: Where the four wheels start in the car's numbers.
_WHEEL_START = 37


def _unpack_wheel(values: tuple[float, ...]) -> WheelState:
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
        _unpack_wheel(
            values[_WHEEL_START + index * 30 : _WHEEL_START + (index + 1) * 30]
        )
        for index in range(4)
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
        turbo_boost=values[157],
        final_ff=values[158],
        pit_limiter=bool(values[159]),
        abs_in_action=bool(values[160]),
        traction_control_in_action=bool(values[161]),
        lap_time_ms=values[162],
        best_lap_time_ms=values[163],
        drivetrain_torque=values[164],
        spline_position=values[166],
        collision_depth=values[167],
        collision_counter=values[168],
        wheels_valid_surface=values[169],
    )


#: The size of the file the patch publishes a car's public state in.
PUBLIC_STATE_SIZE = 104

#: The public state of a car: the packet number, the steering, the engine,
#: the place on the racing line, the speed, five directions, the damage and
#: whether the brakes are on.
_PUBLIC_FORMAT = "<i4f15f5f?"


def unpack_public(data: bytes) -> PublicState:
    """The public state of a car as the patch writes it."""
    values = struct.unpack(_PUBLIC_FORMAT, data[: struct.calcsize(_PUBLIC_FORMAT)])
    return PublicState(
        packet_id=values[0],
        steer=values[1],
        rpm=values[2],
        spline_position=values[3],
        speed_kmh=values[4],
        velocity=values[5:8],
        acc_g=values[8:11],
        look=values[11:14],
        up=values[14:17],
        position=values[17:20],
        car_damage=values[20:25],
        is_braking=bool(values[25]),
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


def published(index: int = 0) -> bool:
    """Whether the patch is publishing the cars of a running session.

    The patch writes a short file for every car while a session is
    running, whether or not a program has taken any of them over. Its
    presence says the game is up and the session is running.
    """
    try:
        with Mapping(_mapping_name("CarPublic", index), 4, False):
            return True
    except CspError:
        return False


def public_state(index: int = 0) -> PublicState | None:
    """The state the patch publishes for a car of the running session.

    The patch writes this for every car of a session, so a car can be
    watched without asking for it. Asking for the car is what makes the
    patch swap the car's controller for one the program feeds, and that is
    wanted when the program drives and not wanted when the game does.
    """
    try:
        with Mapping(_mapping_name("CarPublic", index), PUBLIC_STATE_SIZE, False) as mapping:
            return unpack_public(mapping.read())
    except CspError:
        return None


class SessionControl:
    """The session's own controls: the pause, the restart and the time scale.

    These belong to the session and not to a car, so they are written without
    asking for any car: the program can restart a session whose car the game
    is driving itself.
    """

    def __init__(self) -> None:
        self._sim: Mapping | None = None
        self._sim_v1: Mapping | None = None

    def apply(
        self,
        pause: bool = False,
        restart: bool = False,
        time_scale: float = 1.0,
        disable_collisions: bool = False,
    ) -> None:
        """Control the session the car is in.

        `restart` asks for the session to start again, which is how a lap
        can be repeated without a human pressing anything.

        Both versions of the file are written: the first one carries the
        pause, the restart and the collision switch, and the second adds
        the speed at which time passes.

        The restart is a request and not a state, so the caller takes it
        back once the patch has acted on it.
        """
        if self._sim is None:
            self._sim = Mapping(_session_name("v0"), SIM_STATE_SIZE, True)
            self._sim_v1 = Mapping(_session_name("v1"), SIM_STATE_V1_SIZE, True)
        flags = (int(pause), int(restart), int(disable_collisions))
        self._sim.write(struct.pack("<3Bb", *flags, 0))
        self._sim_v1.write(struct.pack("<3Bbf", *flags, 0, time_scale))

    def restart(self, dwell_s: float = RESTART_DWELL_S) -> None:
        """Ask for the session to start again, and take the request back.

        The patch reads this control as part of the session's own update, so a
        request that is written and left there is a request acted on every
        frame: the session starts again and again, and the window reloads over
        and over. That is what a run on 29 October did, and it looked exactly
        like somebody clicking restart in the game's own menu: the window kept
        flashing and nothing made progress.

        So the request is written, given time for the patch to read it, and
        written back. The write-back is in a `finally`, because a request left
        behind by an interrupted run would leave the game restarting with
        nobody watching it.
        """
        written = False
        try:
            self.apply(restart=True)
            written = True
            time.sleep(dwell_s)
        finally:
            if written:
                self.apply(restart=False)

    def release(self) -> None:
        """Take back every request, without making one.

        A request left in place by an interrupted run outlives the program that
        made it: the patch goes on acting on it with nobody watching, and the
        game reloads until somebody closes it. So a run takes the controls back
        before it asks for anything.

        This writes the flags as they are when nothing is asked for, which is
        also what a session that is not being driven should look like.
        """
        self.apply()

    def close(self) -> None:
        for mapping in (self._sim, self._sim_v1):
            if mapping is not None:
                mapping.close()
        self._sim = None
        self._sim_v1 = None

    def __enter__(self) -> SessionControl:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class CarControls:
    """The controls of one car, and the state of it.

    Creating this creates the controls file, which is how the patch is told
    that a program wants to drive this car. The patch then creates the
    state file, and from that moment the car is ours.

    The patch looks for the controls file when the session's cars are set
    up, so the file has to exist before the session starts. A request that
    arrives later is not seen.
    """

    def __init__(self, index: int = 0) -> None:
        self.index = index
        self._controls = Mapping(_mapping_name("CarControls", index), CONTROLS_SIZE, True)
        self._state: Mapping | None = None
        self._public: Mapping | None = None
        self._session: SessionControl | None = None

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

    def public_state(self) -> PublicState | None:
        """The state the patch publishes for the car, or None.

        The patch writes this for every car of a running session, so it is
        there whether or not a program has taken the car over.
        """
        if self._public is None:
            try:
                self._public = Mapping(
                    _mapping_name("CarPublic", self.index), PUBLIC_STATE_SIZE, False
                )
            except CspError:
                return None
        return unpack_public(self._public.read())

    def apply(self, controls: Controls, car: int = 0) -> None:
        """Tell the car what to do.

        The controls go into the patch's shared memory file and into the
        file the in-game app reads. The patch does not hand the car over on
        this machine, and the app applies them instead.
        """
        self._controls.write(controls.pack())
        channel.write(controls, car)

    def set_session(self, pause: bool = False, restart: bool = False,
                    time_scale: float = 1.0, disable_collisions: bool = False) -> None:
        """Control the session the car is in.

        The session control has no car number: it is one file for the whole
        session, and it comes in two versions. The first carries the pause,
        the restart and the collision switch, and the second adds the speed
        at which time passes.

        The restart is a request and not a state, so the caller takes it
        back once the patch has acted on it.
        """
        if self._session is None:
            self._session = SessionControl()
        self._session.apply(
            pause=pause,
            restart=restart,
            time_scale=time_scale,
            disable_collisions=disable_collisions,
        )

    def close(self) -> None:
        for mapping in (self._state, self._controls):
            if mapping is not None:
                mapping.close()
        if self._session is not None:
            self._session.close()
        self._state = None
        self._session = None
        self._controls = None

    def __enter__(self) -> CarControls:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
