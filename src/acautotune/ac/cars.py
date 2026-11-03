"""What a car says about itself.

Every car declares its own setup parameters in its own `setup.ini`, and the
declaration is not cosmetic: it carries the display name, the physical range,
the step size, and -- crucially -- whether the game stores the physical value
or a click index for that parameter.

That last distinction was settled against real saved setups on this machine.
The CT5V's `PRESSURE_LF` declares `SHOW_CLICKS=0`, `MIN=10`, `MAX=40`,
`STEP=1`, and the user's saved setup holds `VALUE=23`. Read as a physical
value that is 23 psi cold, which on a 26 degree ambient and 37 degree road
lands on the 30 psi the car's own `tyres.ini` calls ideal. Read as an index
it would be 33 psi cold and roughly 40 psi hot, which no street car runs.
The BMW Z4 GT3's `ARB_FRONT` declares `SHOW_CLICKS=2`, `MIN=19000`,
`MAX=154000`, `STEP=9000`, and its saved setup holds `VALUE=4`: as an index
that is 55 000 N/m, and as a physical value it is 4 N/m, which is not a
stiffness.

So: `SHOW_CLICKS=0` means the stored value is physical, and any non-zero
`SHOW_CLICKS` means the stored value is a click index into the range, with
the physical value at `MIN + index * STEP`. A tool that assumed one rule for
every parameter would silently write nonsense into half the cars.

The parameters are read from the car's own file rather than from a hardcoded
list, because the vocabulary differs between cars: one car declares
`[GEARS]`, another declares `[GEAR_1]` through `[GEAR_6]` and
`[FINAL_GEAR_RATIO]`, and a third declares `[DIFF_PRELOAD]`. A list written
for one car is wrong for the next.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .acd import AcdArchive
from .aero import Aero, read_aero
from .ini import find_section, read_ini


class CarDataError(RuntimeError):
    """Raised when a car's data cannot be read."""


@dataclass(frozen=True)
class SetupParameter:
    """One adjustment a car offers, and how the game stores it."""

    key: str
    name: str
    tab: str
    minimum: float
    maximum: float
    step: float
    show_clicks: int
    help_key: str

    @property
    def stores_click_index(self) -> bool:
        """True when the saved value is a click index rather than a physical value."""
        return self.show_clicks > 0

    @property
    def click_count(self) -> int:
        """How many positions the range offers."""
        if self.step <= 0:
            return 1
        return int((self.maximum - self.minimum) / self.step) + 1

    def to_physical(self, stored: float) -> float:
        """The physical value a stored value represents."""
        if self.stores_click_index:
            return self.minimum + stored * self.step
        return stored

    def from_physical(self, physical: float) -> float:
        """The stored value that represents a physical value.

        Click-index parameters round to the nearest click, because the game
        has no way to store a value between two clicks.

        The result is *not* clamped into range. A physical value outside the
        declared range has to be refused by the caller, not quietly pulled
        back to the nearest legal value -- a clamp would turn a mistake into
        a setting the driver never asked for.
        """
        if not self.stores_click_index:
            return physical
        if self.step <= 0:
            return 0
        index = math.floor((physical - self.minimum) / self.step + 0.5)
        return float(index)

    def physical_is_legal(self, physical: float) -> bool:
        """Whether a physical value lies inside the declared range."""
        return self.minimum - 1e-9 <= physical <= self.maximum + 1e-9

    def is_legal(self, stored: float) -> bool:
        """Whether a stored value is one the game can accept.

        A physical parameter is legal when it lies inside the declared range.
        A click-index parameter is legal when it is a whole number of clicks
        inside the range.
        """
        if self.stores_click_index:
            if stored < 0 or stored > self.click_count - 1:
                return False
            return float(stored).is_integer()
        return self.physical_is_legal(stored)


#: The factors a stored file can be out by, largest first. A saved setup that
#: holds tenths where the car declares whole degrees is out by ten; the list
#: stops at three orders because nothing on this machine is further out.
STORED_SCALES = (10.0, 100.0, 1000.0, 0.1, 0.01, 0.001)


def derive_stored_scale(parameter: SetupParameter, stored_values: Sequence[float]) -> float | None:
    """The factor that reconciles a saved value with its own declaration.

    Some cars write a value in a finer unit than their `setup.ini` declares —
    measured on this machine, four cambers are tenths of a degree. The factor
    that converts them is derived and never listed, and only where the
    evidence allows exactly one answer:

    * every stored value is outside the declared range as written;
    * exactly one whole power of ten brings **all** of them inside it.

    None otherwise. One value that is already legal means the file agrees with
    its declaration and there is nothing to reconcile. Where several factors
    work, the smallest correction wins — the factor nearest one — because a
    declaration that spans zero stays satisfied however far a value is
    divided (`-13` is inside `-3..0.5` after dividing by ten, by a hundred or
    by a thousand), and a file out by a thousand when ten explains it is not
    an explanation worth having. `ADR-0064`.
    """
    if not stored_values:
        return None
    if any(parameter.is_legal(value) for value in stored_values):
        return None
    working = [
        scale
        for scale in STORED_SCALES
        if all(parameter.is_legal(value * scale) for value in stored_values)
    ]
    if not working:
        return None
    return min(working, key=lambda scale: abs(math.log10(scale)))


def scaled(value: float, scale: float) -> float:
    """A stored value in the unit its declaration describes, exactly.

    The multiplication is done in decimal rather than in binary floating
    point, because the float round trip is not exact: measured here,
    `-48 * 0.1` returns `-48.00000000000001` when it is divided back, and a
    value like that written into a setup file is a value the game reads as
    something else. The factor is always a whole power of ten, which decimal
    represents exactly, so the conversion is exact in both directions.
    """
    return float(Decimal(str(value)) * Decimal(str(scale)))


def unscaled(value: float, scale: float) -> float:
    """A value in the declared unit, back in the representation the file holds."""
    return float(Decimal(str(value)) / Decimal(str(scale)))


@dataclass(frozen=True)
class DamperZone:
    """Where one car says the fast branch of its damper begins, in metres per second.

    The car writes this itself, in its own `suspensions.ini`, for each axle and
    for each direction the damper works in. It is a physical declaration, not a
    setup adjustment: the boundary is not something the user can change, so the
    band the diagnosis talks about has to come from the car's own file.
    """

    axle: str
    direction: str
    boundary_m_s: float
    key: str
    section: str


@dataclass(frozen=True)
class Compound:
    """One tyre compound the car offers.

    `static_pressure` is the cold pressure the car is set up with, and
    `ideal_pressure` is the pressure it wants once the tyre is hot. A cold
    setting below the static pressure is off the car's own recommendation,
    so the tool refuses to write one.
    """

    name: str
    ideal_pressure_front: float | None
    ideal_pressure_rear: float | None
    static_pressure_front: float | None = None
    static_pressure_rear: float | None = None


@dataclass(frozen=True)
class CarSpec:
    """Everything the tool needs to know about one car."""

    car_id: str
    root: Path
    parameters: dict[str, SetupParameter]
    compounds: tuple[Compound, ...]
    source: str
    mass_kg: float | None = None
    steer_lock_deg: float | None = None
    steer_ratio: float | None = None
    wheelbase_m: float | None = None
    version: str | None = None
    aero: Aero = field(default_factory=lambda: Aero(car_id=""))
    damper_zones: tuple[DamperZone, ...] = ()
    #: The name the game gives this car, which is what a session's log says
    #: when it says whose car it was.
    screen_name: str = ""

    @property
    def road_wheel_lock_deg(self) -> float | None:
        """How far the front road wheels turn at full lock, in degrees.

        The car declares the lock of the steering wheel and the ratio
        between the wheel and the road wheels, so the road wheel's angle
        follows from the car's own files rather than from a number written
        down here.
        """
        if self.steer_lock_deg is None or not self.steer_ratio:
            return None
        return self.steer_lock_deg / self.steer_ratio

    @property
    def parameter_keys(self) -> tuple[str, ...]:
        return tuple(self.parameters)

    def find_by_name(self, *words: str) -> SetupParameter | None:
        """The adjustment whose name on the setup screen contains these words.

        The key a car uses for an adjustment is not the same on every car
        -- the brake bias is ``FRONT_BIAS`` on some and something else on
        others -- but the name the driver reads is much closer to one, and
        it is what the rule book is written in.
        """
        for parameter in self.parameters.values():
            name = parameter.name.lower()
            if all(word.lower() in name for word in words):
                return parameter
        return None

    def parameter(self, key: str) -> SetupParameter:
        try:
            return self.parameters[key.upper()]
        except KeyError:
            raise CarDataError(
                f"{self.car_id} has no setup parameter {key!r}; it has "
                + ", ".join(sorted(self.parameters))
            ) from None

    def has(self, key: str) -> bool:
        return key.upper() in self.parameters

    def by_tab(self, tab: str) -> tuple[SetupParameter, ...]:
        return tuple(p for p in self.parameters.values() if p.tab.upper() == tab.upper())

    def zone_for(self, axle: str, direction: str) -> DamperZone | None:
        """The band boundary the car declares for one axle and one direction.

        None when the car declares none, which is the answer the diagnosis has
        to be able to say: a band boundary invented by the tool is not the
        boundary this car runs on.
        """
        for zone in self.damper_zones:
            if zone.axle == axle and zone.direction == direction:
                return zone
        return None


def damper_zones_from_sections(sections: tuple) -> tuple[DamperZone, ...]:
    """The velocity boundaries a car declares for its damper's branches.

    Nothing is assumed here, and no key name is written down as a list: the
    boundary is whatever key the car writes that names a threshold velocity,
    and the direction is the word the car itself puts in that key. A car that
    writes no such key has no band boundary, and the histogram then says that
    rather than inventing one.

    A boundary of zero is the car's own answer and is kept. The `tatuusfa1`
    writes `DAMP_FAST_BUMPTHRESHOLD = 0.0` in `[FRONT]`, which says the branch
    begins at zero and the whole of that direction is that branch; refusing the
    value would make a car that can be driven unreadable.
    """
    zones: list[DamperZone] = []
    for section in sections:
        axle = _axle_of_section(section.name)
        if axle is None:
            continue
        for key, raw in section.values.items():
            if "THRESHOLD" not in key:
                continue
            direction = _direction_of_key(key)
            if direction is None:
                continue
            try:
                value = float(raw.strip())
            except ValueError:
                raise CarDataError(
                    f"{key} in [{section.name}] holds {raw!r}, which is not a velocity"
                ) from None
            if value < 0:
                raise CarDataError(
                    f"{key} in [{section.name}] declares {value}, which is not a velocity "
                    "the damper can have a branch boundary at"
                )
            zones.append(
                DamperZone(
                    axle=axle,
                    direction=direction,
                    boundary_m_s=value,
                    key=key,
                    section=section.name,
                )
            )
    return tuple(zones)


def _axle_of_section(name: str) -> str | None:
    """The axle a section of the car's suspension file names, when it names one."""
    upper = name.strip().upper()
    if "FRONT" in upper:
        return "front"
    if "REAR" in upper:
        return "rear"
    return None


def _direction_of_key(key: str) -> str | None:
    """The direction a threshold key names: bump, or the wheel returning, which is rebound."""
    upper = key.strip().upper()
    if "BUMP" in upper:
        return "bump"
    if "REBOUND" in upper:
        return "rebound"
    return None


def list_cars(install_root: Path) -> list[str]:
    """Every car id in the installation, sorted."""
    cars_root = install_root / "content" / "cars"
    if not cars_root.is_dir():
        return []
    return sorted(
        entry.name
        for entry in cars_root.iterdir()
        if entry.is_dir() and not entry.name.startswith("_")
    )


def pressure_floor(spec: CarSpec, key: str) -> float | None:
    """The cold pressure the car is set up with, for that axle.

    The car declares it in its own tyres file, as the pressure the tyre is meant
    to run at when it is cold. A setting below that is off the car's own
    recommendation, and no route writes one: the prescription refuses to offer
    it and the writer refuses to write it.
    """
    if not key.upper().startswith("PRESSURE") or not spec.compounds:
        return None
    compound = spec.compounds[0]
    axle = key[-1].upper()
    if axle == "F":
        return compound.static_pressure_front
    if axle == "R":
        return compound.static_pressure_rear
    return None


def classify_cars(install_root: Path) -> dict[str, str]:
    """Where each car's physics comes from.

    Not every folder under `content/cars` is a car with physics. Some are
    stubs -- a badge, a preview and a description for a car that lives
    elsewhere, which is how DLC content is laid out. A stub has no `data.acd`
    and no `data/` folder, and cannot be tuned, so it is worth saying so
    plainly rather than reporting a decode failure.
    """
    kinds: dict[str, str] = {}
    for car_id in list_cars(install_root):
        car_root = install_root / "content" / "cars" / car_id
        if (car_root / "data.acd").is_file():
            kinds[car_id] = "archive"
        elif (car_root / "data" / "setup.ini").is_file():
            kinds[car_id] = "loose"
        else:
            kinds[car_id] = "stub"
    return kinds


def list_cars_with_physics(install_root: Path) -> list[str]:
    """The cars that can actually be tuned."""
    return sorted(car_id for car_id, kind in classify_cars(install_root).items() if kind != "stub")


def read_car_file(install_root: Path, car_id: str, filename: str) -> str | None:
    """Read one of a car's own data files, loose or out of the packed archive.

    Most cars ship their data only inside `data.acd`, so the archive is the
    normal path and the loose folder is the exception.
    """
    text, _source = _read_data_file(install_root, car_id, filename)
    return text


def _read_data_file(install_root: Path, car_id: str, filename: str) -> tuple[str | None, str]:
    """Read one of a car's data files, loose or out of the packed archive.

    Most cars ship their data only inside `data.acd`, so the archive is the
    normal path and the loose folder is the exception.
    """
    car_root = install_root / "content" / "cars" / car_id

    loose = car_root / "data" / filename
    if loose.is_file():
        try:
            return loose.read_text(encoding="utf-8", errors="replace"), "loose"
        except OSError:
            pass

    archive = car_root / "data.acd"
    if archive.is_file():
        acd = AcdArchive.from_file(archive, car_id)
        text = acd.read_text(filename)
        if text is not None:
            return text, "archive"

    return None, "missing"


def _parameters_from_setup_ini(text: str) -> dict[str, SetupParameter]:
    """Parse the parameter declarations out of a car's `setup.ini`."""
    parameters: dict[str, SetupParameter] = {}
    for section in read_ini(text):
        minimum = section.get_float("MIN")
        maximum = section.get_float("MAX")
        if minimum is None or maximum is None:
            # Not an adjustment: `[DISPLAY_METHOD]`, `[GEARS]` and similar
            # declare behaviour rather than a value.
            continue
        # A step the car declares is kept as it declares it, even a zero.
        # A zero step says the adjustment has no grid, and the rest of the
        # tool refuses a change it cannot place on one; folding it to 1.0
        # here would silently move the value onto a grid the car never
        # described. Only a step the car does not declare at all falls back.
        declared_step = section.get_float("STEP")
        parameters[section.name.upper()] = SetupParameter(
            key=section.name.upper(),
            name=section.get("NAME", section.name) or section.name,
            tab=section.get("TAB", "") or "",
            minimum=minimum,
            maximum=maximum,
            step=1.0 if declared_step is None else declared_step,
            show_clicks=section.get_int("SHOW_CLICKS", 0) or 0,
            help_key=section.get("HELP", "") or "",
        )
    return parameters


def _compounds_from_tyres_ini(text: str) -> tuple[Compound, ...]:
    """Read the tyre compounds and their ideal pressures out of `tyres.ini`.

    `[FRONT]` and `[REAR]` are the default compound; `[FRONT_1]` and
    `[REAR_1]` are the next one, and so on. The names must be matched
    exactly, or a compound's pressure lands on the wrong axle.
    """
    sections = read_ini(text)
    compounds: list[Compound] = []

    index = 0
    while True:
        suffix = "" if index == 0 else f"_{index}"
        front = find_section(sections, f"FRONT{suffix}")
        rear = find_section(sections, f"REAR{suffix}")
        if front is None and rear is None:
            break
        compounds.append(
            Compound(
                name=(front or rear).get("NAME", f"compound {index}") or f"compound {index}",
                ideal_pressure_front=front.get_float("PRESSURE_IDEAL") if front else None,
                ideal_pressure_rear=rear.get_float("PRESSURE_IDEAL") if rear else None,
                static_pressure_front=front.get_float("PRESSURE_STATIC") if front else None,
                static_pressure_rear=rear.get_float("PRESSURE_STATIC") if rear else None,
            )
        )
        index += 1

    if not compounds:
        default = find_section(sections, "COMPOUND_DEFAULT")
        compounds.append(
            Compound(
                name=(default.get("NAME") if default else None) or "default",
                ideal_pressure_front=None,
                ideal_pressure_rear=None,
            )
        )
    return tuple(compounds)


def corner_sibling(key: str) -> str | None:
    """The other corner of the same axle, or None when there is not one.

    A car that has a spring rate per corner has one for the left and one
    for the right, and a mechanic who softens the front springs softens
    both of them: a car with one soft front spring and one stiff is a car
    that pulls to one side, and its behaviour in a corner tells you about
    the asymmetry rather than about the balance.

    The corner codes are the same on every car -- the side first, then the
    axle -- so the sibling can be found from the name alone.
    """
    name = key.strip().upper()
    for code, other in (("LF", "RF"), ("RF", "LF"), ("LR", "RR"), ("RR", "LR")):
        if name.endswith(code):
            return name[: -len(code)] + other
    return None


def read_car(install_root: Path, car_id: str) -> CarSpec:
    """Read one car's setup parameter space and tyre compounds."""
    car_root = install_root / "content" / "cars" / car_id
    if not car_root.is_dir():
        raise CarDataError(f"no such car in the installation: {car_id}")

    setup_text, source = _read_data_file(install_root, car_id, "setup.ini")
    if setup_text is None:
        if source == "missing":
            raise CarDataError(
                f"{car_id} has no physics data in the installation: no data.acd and no "
                "data/setup.ini. This is a UI stub for a car that lives elsewhere, "
                "not a car that can be tuned."
            )
        raise CarDataError(f"{car_id} has no readable setup.ini")

    tyres_text, _ = _read_data_file(install_root, car_id, "tyres.ini")
    handling = _handling_from_car_files(install_root, car_id)
    suspension_text, _ = _read_data_file(install_root, car_id, "suspensions.ini")

    def read_data(name: str) -> str | None:
        """One of the car's own data files, loose or out of the packed archive."""
        text, _source = _read_data_file(install_root, car_id, name)
        return text

    return CarSpec(
        car_id=car_id,
        root=car_root,
        parameters=_parameters_from_setup_ini(setup_text),
        compounds=_compounds_from_tyres_ini(tyres_text) if tyres_text else (),
        source=source,
        mass_kg=handling.get("mass_kg"),
        steer_lock_deg=handling.get("steer_lock_deg"),
        steer_ratio=handling.get("steer_ratio"),
        wheelbase_m=handling.get("wheelbase_m"),
        version=_version_from_car_files(install_root, car_id),
        damper_zones=damper_zones_from_sections(read_ini(suspension_text))
        if suspension_text
        else (),
        aero=read_aero(read_data, car_id),
        screen_name=_screen_name(read_data("car.ini")),
    )


def _screen_name(car_ini: str | None) -> str:
    """The name the game gives this car.

    It is the same name the game reports for a car in a running session, so a
    log that says which car it was can be checked against the car the tool was
    asked about.
    """
    if not car_ini:
        return ""
    section = find_section(read_ini(car_ini), "INFO")
    if section is None:
        return ""
    return (section.get("SCREEN_NAME", "") or "").strip()


def _handling_from_car_files(install_root: Path, car_id: str) -> dict[str, float]:
    """What the car declares about itself: its mass, its steering and its wheelbase."""
    values: dict[str, float] = {}
    for filename, names in (
        (
            "car.ini",
            (("TOTALMASS", "mass_kg"), ("STEER_LOCK", "steer_lock_deg"), ("STEER_RATIO", "steer_ratio")),
        ),
        ("suspensions.ini", (("WHEELBASE", "wheelbase_m"),)),
    ):
        text, _source = _read_data_file(install_root, car_id, filename)
        if not text:
            continue
        for section in read_ini(text):
            for name, key in names:
                number = section.get_float(name)
                if number is not None:
                    values[key] = number
    return values


def _version_from_car_files(install_root: Path, car_id: str) -> str | None:
    """The version the car declares for its own data.

    The version is what tells the patch whether the car's data is in the
    game's own format or in the patch's own: a version beginning with
    `extended-` is the patch's, and such a car runs the patch's physics
    whatever the patch's global switch says. The game's own cars declare a
    plain number.
    """
    text, _source = _read_data_file(install_root, car_id, "car.ini")
    if not text:
        return None
    for section in read_ini(text):
        version = section.get("VERSION")
        if version:
            return version.strip()
    return None


def car_all_parameters(install_root: Path, car_id: str) -> dict[str, SetupParameter]:
    """All adjustable setup parameters for a car with strict legitimate boundaries.

    Combines setup.ini declared parameters with auxiliary parameters declared in
    electronics.ini (ABS, TRACTION_CONTROL), tyres.ini (TYRES compound index),
    car.ini (FUEL capacity), and transmission ratios (INTERNAL_GEAR_*, FINAL_RATIO).
    """
    spec = read_car(install_root, car_id)
    params = dict(spec.parameters)

    # 1. Electronics: ABS and TRACTION_CONTROL
    elec_text, _ = _read_data_file(install_root, car_id, "electronics.ini")
    elec_ini = read_ini(elec_text) if elec_text else ()

    abs_sec = find_section(elec_ini, "ABS")
    if abs_sec:
        present = abs_sec.get_int("PRESENT", 1)
        if present == 0:
            max_c = 0
        else:
            curve = (abs_sec.get("CURVE") or "").strip()
            if curve:
                lut_text, _ = _read_data_file(install_root, car_id, curve)
                count = len([line for line in (lut_text or "").splitlines() if line.strip()])
                max_c = max(0, count - 1)
            else:
                max_c = 1
        params["ABS"] = SetupParameter(
            key="ABS",
            name="Anti-Lock Braking System (ABS)",
            tab="ELECTRONICS",
            minimum=0.0,
            maximum=float(max_c),
            step=1.0,
            show_clicks=1,
            help_key="",
        )
    elif "ABS" not in params:
        params["ABS"] = SetupParameter(
            key="ABS",
            name="Anti-Lock Braking System (ABS)",
            tab="ELECTRONICS",
            minimum=0.0,
            maximum=1.0,
            step=1.0,
            show_clicks=1,
            help_key="",
        )

    tc_sec = find_section(elec_ini, "TRACTION_CONTROL")
    if tc_sec:
        present = tc_sec.get_int("PRESENT", 1)
        if present == 0:
            max_c = 0
        else:
            curve = (tc_sec.get("CURVE") or "").strip()
            if curve:
                lut_text, _ = _read_data_file(install_root, car_id, curve)
                count = len([line for line in (lut_text or "").splitlines() if line.strip()])
                max_c = max(0, count - 1)
            else:
                max_c = 1
        params["TRACTION_CONTROL"] = SetupParameter(
            key="TRACTION_CONTROL",
            name="Traction Control (TC)",
            tab="ELECTRONICS",
            minimum=0.0,
            maximum=float(max_c),
            step=1.0,
            show_clicks=1,
            help_key="",
        )
    elif "TRACTION_CONTROL" not in params:
        params["TRACTION_CONTROL"] = SetupParameter(
            key="TRACTION_CONTROL",
            name="Traction Control (TC)",
            tab="ELECTRONICS",
            minimum=0.0,
            maximum=1.0,
            step=1.0,
            show_clicks=1,
            help_key="",
        )

    # 2. Tyres compound index
    num_compounds = max(1, len(spec.compounds))
    params["TYRES"] = SetupParameter(
        key="TYRES",
        name="Tyre Compound",
        tab="TYRES",
        minimum=0.0,
        maximum=float(num_compounds - 1),
        step=1.0,
        show_clicks=1,
        help_key="",
    )

    # 3. Fuel level
    if "FUEL" not in params:
        car_text, _ = _read_data_file(install_root, car_id, "car.ini")
        car_ini = read_ini(car_text) if car_text else ()
        fuel_sec = find_section(car_ini, "FUEL")
        max_fuel = fuel_sec.get_float("MAX_FUEL", 100.0) if fuel_sec else 100.0
        params["FUEL"] = SetupParameter(
            key="FUEL",
            name="Fuel",
            tab="GENERIC",
            minimum=0.0,
            maximum=max_fuel,
            step=1.0,
            show_clicks=0,
            help_key="",
        )

    # 4. Brake power multiplier
    if "BRAKE_POWER_MULT" not in params:
        params["BRAKE_POWER_MULT"] = SetupParameter(
            key="BRAKE_POWER_MULT",
            name="Brake Power",
            tab="BRAKES",
            minimum=0.0,
            maximum=100.0,
            step=1.0,
            show_clicks=0,
            help_key="",
        )

    # 5. Engine limiter
    if "ENGINE_LIMITER" not in params:
        params["ENGINE_LIMITER"] = SetupParameter(
            key="ENGINE_LIMITER",
            name="Engine Limiter",
            tab="DRIVETRAIN",
            minimum=0.0,
            maximum=100.0,
            step=1.0,
            show_clicks=0,
            help_key="",
        )

    # 6. Gearbox & Final ratio
    setup_text, _ = _read_data_file(install_root, car_id, "setup.ini")
    if setup_text:
        setup_ini = read_ini(setup_text)
        for s in setup_ini:
            if s.name.startswith("GEAR_") and not s.name.startswith("GEARS"):
                with contextlib.suppress(Exception):
                    gear_num = int(s.name.split("_")[1])
                    target_key = f"INTERNAL_GEAR_{gear_num + 1}"
                    if target_key not in params:
                        ratios_file = (s.get("RATIOS") or "").strip()
                        count = 1
                        if ratios_file:
                            rto_text, _ = _read_data_file(install_root, car_id, ratios_file)
                            if rto_text:
                                count = len([line for line in rto_text.splitlines() if line.strip()])
                        params[target_key] = SetupParameter(
                            key=target_key,
                            name=s.get("NAME", target_key),
                            tab="GEARS",
                            minimum=0.0,
                            maximum=float(max(1, count) - 1),
                            step=1.0,
                            show_clicks=1,
                            help_key="",
                        )
            elif s.name == "FINAL_GEAR_RATIO" and "FINAL_RATIO" not in params:
                ratios_file = (s.get("RATIOS") or "").strip()
                count = 1
                if ratios_file:
                    rto_text, _ = _read_data_file(install_root, car_id, ratios_file)
                    if rto_text:
                        count = len([line for line in rto_text.splitlines() if line.strip()])
                params["FINAL_RATIO"] = SetupParameter(
                    key="FINAL_RATIO",
                    name=s.get("NAME", "Final Ratio"),
                    tab="GEARS",
                    minimum=0.0,
                    maximum=float(max(1, count) - 1),
                    step=1.0,
                    show_clicks=1,
                    help_key="",
                )

    return params
