from __future__ import annotations

import contextlib
import importlib.util
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from .bridge import _version_of

from ..paths import app_root

#: Where the check puts the copy of the bridge it drives.
#:
#: The project's own `var/` folder, which is listed in `.gitignore`, and not
#: the system temporary directory: an intermediate result belongs in the
#: project, where it can be found.
SCRATCH_ROOT = app_root() / "var" / "bridge-check"

# Proves that the bridge installed in the game can actually write a row.
#
# A bridge that cannot write a row does not fail loudly. It leaves a log
# with a header and no rows, which looks exactly like a session that never
# happened -- and that is how a sixteen-minute stint was lost on 26 October
# 2026, to a one-argument call that raised on every sample.
#
# So the tool does not take the bridge on trust. It copies the file that is
# in the game, points it at a temporary folder, and drives it the way the
# game drives it, with a stand-in for the game's own API. If it writes a
# row, the bridge in the game works. If it does not, the tool says so
# *before* anyone is asked to spend a stint finding out.
#
# Nothing is written into the game. The copy is in a temporary folder, and
# so is the log it writes.

#: The shape of each channel the game publishes.
#:
#: This is the game's API, not the bridge's: the bridge discovers the shape
#: at run time, and the stand-in has to answer the way the game answers, or
#: the check would be testing the stand-in rather than the bridge.
#:
#: "scalar"    one number for the car
#: "vector"    three numbers for the car (the accelerations, the velocities)
#: "pair"      two numbers for the car (the ride heights, front and rear)
#: "wheels"    four numbers, one per corner
#: "per_wheel" one number for the corner that is named
#: "triple"    three numbers for the corner that is named (the tyre temperatures)
#: "aero"      one number, selected by the aero selector
SHAPES = {
    "SpeedKMH": "scalar",
    "SpeedMS": "scalar",
    "Gas": "scalar",
    "Brake": "scalar",
    "Clutch": "scalar",
    "Steer": "scalar",
    "Gear": "scalar",
    "RPM": "scalar",
    "AccG": "vector",
    "LocalVelocity": "vector",
    "LocalAngularVelocity": "vector",
    "NormalizedSplinePosition": "scalar",
    "RideHeight": "pair",
    "LapCount": "scalar",
    "LapTime": "scalar",
    "LastLap": "scalar",
    "BestLap": "scalar",
    "LapInvalidated": "scalar",
    "DrsEnabled": "scalar",
    "KersCharge": "scalar",
    "IsEngineLimiterOn": "scalar",
    "TurboBoost": "scalar",
    "TyreSurfaceDef": "scalar",
    "Mz": "wheels",
    "SlipAngle": "wheels",
    "SlipAngleContactPatch": "wheels",
    "SlipRatio": "wheels",
    "TyreSlip": "wheels",
    "Load": "wheels",
    "CamberDeg": "wheels",
    "DynamicPressure": "wheels",
    "CurrentTyresCoreTemp": "wheels",
    "TyreLoadedRadius": "wheels",
    "TyreDirtyLevel": "wheels",
    "ToeInDeg": "per_wheel",
    "LastTyresTemp": "triple",
    "Aero": "aero",
}


class _Channel:
    """One of the game's channel constants, with the shape it answers in."""

    def __init__(self, name: str, shape: str) -> None:
        self.name = name
        self.shape = shape

    def __repr__(self) -> str:  # pragma: no cover - only for messages
        return f"CS.{self.name}"


class _Channels:
    """`acsys.CS`, the game's list of channels.

    The game publishes more channels than any one car uses, and the bridge
    asks only for the ones it wants, so an unknown name still resolves: the
    stand-in answers a single number for a channel it has never heard of.
    """

    def __init__(self) -> None:
        self._made: dict[str, _Channel] = {}

    def __getattr__(self, name: str) -> _Channel:
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._made:
            self._made[name] = _Channel(name, SHAPES.get(name, "scalar"))
        return self._made[name]


class _Aero:
    """`acsys.AERO`, the selectors for the aerodynamic readings."""

    CD = 0
    CL_Front = 1
    CL_Rear = 2


class _AcStub:
    """The part of the game's `ac` module the bridge uses."""

    def __init__(self) -> None:
        self.connected = True
        self.calls = 0

    def isConnected(self, car: int) -> bool:
        return self.connected

    def getCarMinHeight(self, car: int) -> float:
        return 0.055

    def getCarState(self, car: int, channel: object, index: int | None = None) -> object:
        self.calls += 1
        shape = getattr(channel, "shape", "scalar")
        if index is None:
            if shape == "vector":
                return (0.0, 0.0, 0.0)
            if shape == "pair":
                return (0.08, 0.09)
            if shape == "wheels":
                return (1.0, 2.0, 3.0, 4.0)
            return 1.0
        if shape == "triple":
            return (10.0, 11.0, 12.0)
        return 0.5


class _PatchFunctions:
    """The patch's own functions, as the game exposes them.

    The patch adds about two hundred functions to the game's own API, and
    they do not all take the same arguments: some want the corner alone,
    some want the car and the corner, and some want nothing at all. The
    bridge works the call out at run time, so the stand-in has to give the
    same function the same call every time.

    The patch's own description says which of the functions take the car
    and the wheel and which take the wheel alone. The functions it does not
    describe are given the wheel alone here, and the bridge does not rely
    on the guess: it asks the function which call it answers.
    """

    #: The functions that want the wheel and nothing else.
    CORNER_ONLY = {
        "ext_getDamperTravel",
        "ext_getDamperForce",
        "ext_getBumpstopDisp",
        "ext_getSpringForce",
        "ext_getSuspensionTravel",
        "ext_getToe",
        "ext_getBrakeCoreTemp",
        "ext_getTireLoadedRadius",
    }

    #: The functions that want the car and the wheel.
    CAR_AND_WHEEL = {
        "ext_getTyreCarcassTemp",
        "ext_getTyreGrain",
        "ext_getTyreBlister",
        "ext_getTyreFlatSpot",
        "ext_getTyreVirtualKM",
        "ext_getTyreTempI",
        "ext_getTyreTempM",
        "ext_getTyreTempO",
    }

    #: The functions that want the car and nothing else.
    CAR_ONLY = {
        "ext_isExtendedPhysics",
        "ext_getAltitude",
        "ext_getTyreIsHot",
    }

    #: The functions that want nothing at all.
    NO_ARGUMENTS = {
        "ext_getAeroSpeed",
        "ext_getAeroRoll",
        "ext_getDrag",
        "ext_getDownforce",
        "ext_getCurrentTorque",
        "ext_getSteerTorque",
    }

    def __getattr__(self, name: str) -> object:
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self.CORNER_ONLY:
            return self._corner
        if name in self.CAR_AND_WHEEL:
            return self._car_and_wheel
        if name in self.CAR_ONLY:
            return self._car
        if name in self.NO_ARGUMENTS:
            return self._nothing
        raise AttributeError(name)

    def _corner(self, corner: int) -> float:
        return 0.01 * (corner + 1)

    def _car_and_wheel(self, car: int, wheel: int) -> float:
        return 0.02 * (car + 1) * (wheel + 1)

    def _car(self, car: int) -> bool:
        return True

    def _nothing(self) -> float:
        return 0.5


#: Every function the patch adds, as the check hands them to the bridge.
PATCH_FUNCTIONS = sorted(
    _PatchFunctions.CORNER_ONLY
    | _PatchFunctions.CAR_AND_WHEEL
    | _PatchFunctions.CAR_ONLY
    | _PatchFunctions.NO_ARGUMENTS
)


def _modules() -> tuple[ModuleType, ModuleType]:
    """The stand-in `ac` and `acsys` modules."""
    acsys = ModuleType("acsys")
    acsys.CS = _Channels()  # type: ignore[attr-defined]
    acsys.AERO = _Aero()  # type: ignore[attr-defined]
    stub = _AcStub()
    ac = ModuleType("ac")
    ac.getCarState = stub.getCarState  # type: ignore[attr-defined]
    ac.isConnected = stub.isConnected  # type: ignore[attr-defined]
    ac.getCarMinHeight = stub.getCarMinHeight  # type: ignore[attr-defined]
    patch = _PatchFunctions()
    for name in PATCH_FUNCTIONS:
        setattr(ac, name, getattr(patch, name))
    return ac, acsys


@dataclass(frozen=True)
class BridgeCheck:
    """The result of driving the installed bridge."""

    path: Path | None
    version: str | None
    ok: bool
    rows: int
    columns: int
    detail: str

    @property
    def description(self) -> str:
        """One line saying what the check found."""
        if self.path is None:
            return self.detail
        if self.ok:
            return (
                f"self-test: the bridge in the game writes rows "
                f"({self.rows} rows, {self.columns} channels, version {self.version})"
            )
        return f"self-test failed: {self.detail}"


def _close(module: object) -> None:
    """Close the log file the bridge opened, if it opened one.

    The game closes it when it exits. The check has to close it too --
    including when the bridge died half way through, which is exactly the
    case the check is looking for. Otherwise Windows keeps the file locked
    and the temporary folder cannot be removed.
    """
    handle = getattr(module, "_state", {}).get("handle")
    if handle is None:
        return
    with contextlib.suppress(Exception):
        handle.close()


def _run(module_path: Path, work: Path, samples: int) -> tuple[int, int, str]:
    """Drive one bridge the way the game drives it. Returns rows, columns, problem."""
    ac_module, acsys_module = _modules()
    previous = {name: sys.modules.get(name) for name in ("ac", "acsys")}
    sys.modules["ac"] = ac_module
    sys.modules["acsys"] = acsys_module
    module = None
    try:
        spec = importlib.util.spec_from_file_location("actelemetry_under_test", module_path)
        if spec is None or spec.loader is None:
            return 0, 0, "the bridge file could not be loaded"
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception as error:  # the bridge refused to load
            return 0, 0, f"the bridge refused to load: {error!r}"

        module.acMain("1.16.4")
        for _ in range(samples):
            # The bridge samples on its own clock, so give it the time it
            # waits for between two samples.
            time.sleep(0.03)
            module.acUpdate(0.02)
    except Exception as error:  # the bridge raised out of the game
        return 0, 0, f"the bridge raised out of acUpdate: {error!r}"
    finally:
        if module is not None:
            _close(module)
        for name, old in previous.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old

    logs = sorted(work.glob("ac-*.csv"))
    if not logs:
        return 0, 0, "the bridge wrote no log at all"
    lines = logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()
    if len(lines) < 2:
        return 0, 0, "the bridge wrote a header and no rows"
    header = lines[0].split(",")
    rows = len(lines) - 1
    for line in lines[1:]:
        if len(line.split(",")) != len(header):
            return rows, len(header), "a row does not match the header"
    # A row that is the right width but holds nothing is a bridge that reads
    # no channel at all. The game's own speed is the reading to look for: it
    # is there in every car, and it is never empty when the car is there.
    if "speed_kmh" in header:
        index = header.index("speed_kmh")
        if index < len(lines[1].split(",")) and not lines[1].split(",")[index]:
            return rows, len(header), "the bridge read nothing from the car"
    return rows, len(header), ""

def check(install_root: Path, samples: int = 5) -> BridgeCheck:
    """Drive the bridge installed in the game and report what it did."""
    installed = install_root / "apps" / "python" / "actelemetry"
    source = installed / "actelemetry.py"
    if not source.is_file():
        return BridgeCheck(
            path=None,
            version=None,
            ok=False,
            rows=0,
            columns=0,
            detail="no telemetry bridge is installed in the game",
        )

    scratch = SCRATCH_ROOT
    scratch.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="acbridge-", dir=scratch))
    try:
        work = temporary / "actelemetry"
        work.mkdir()
        try:
            for item in installed.iterdir():
                if item.is_file() and item.suffix == ".py":
                    shutil.copy2(item, work / item.name)
            shutil.copy2(source, work / "actelemetry.py")
        except OSError as error:
            return BridgeCheck(
                path=source,
                version=_version_of(source),
                ok=False,
                rows=0,
                columns=0,
                detail=f"the installed bridge could not be copied: {error}",
            )

        # The copy writes into the scratch folder, never into the game and
        # never into the user's real telemetry folder.
        (work / "config.ini").write_text(
            f"output_dir = {work}\n", encoding="utf-8"
        )

        rows, columns, problem = _run(work / "actelemetry.py", work, samples)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)

    return BridgeCheck(
        path=source,
        version=_version_of(source),
        ok=not problem and rows > 0,
        rows=rows,
        columns=columns,
        detail=problem or "",
    )
