from __future__ import annotations

import math
from dataclasses import dataclass, field

from ..ac.aero import Aero
from ..ac.cars import CarSpec, read_car, read_car_file
from ..ac.ini import read_ini
from ..ac.powertrain import Powertrain, read_powertrain
from ..ac.setups import SetupValues
from ..ac.tyres import Tyre, read_tyres
from ..paths import AcPaths

#: The gravity of the earth, in metres per second squared.
GRAVITY = 9.81


@dataclass(frozen=True)
class Vehicle:
    """The car, assembled for the time layer out of the car's own files.

    The parts the model needs are the mass, the wings and their tables, the
    engine and the gears, and the radius of the tyre. Everything here comes
    from the car; nothing is written down in this project.
    """

    car_id: str
    mass_kg: float
    aero: Aero
    powertrain: Powertrain
    tyre_radius_m: float
    tyres: tuple[Tyre, ...] = ()
    rod_length_m: dict[str, float] = field(default_factory=dict)

    def downforce_n(
        self,
        speed_ms: float,
        angles: dict[str, float],
        heights: dict[str, float] | None = None,
    ) -> float:
        """The force the car is pushed down by, at a speed.

        A wing the car does not declare at that angle is left out, so a
        change to one wing does not invent a change to another.
        """
        return self.aero.downforce_n(speed_ms, angles, heights)

    def drag_n(
        self,
        speed_ms: float,
        angles: dict[str, float],
        heights: dict[str, float] | None = None,
    ) -> float:
        """The force the car is pushed back by, at a speed."""
        return self.aero.drag_n(speed_ms, angles, heights)

    def weight_n(self) -> float:
        """The weight of the car on the ground, in newtons."""
        return self.mass_kg * GRAVITY

    def drive_force_n(self, speed_ms: float) -> float:
        """The force the engine and the gears make at the wheels, at a speed.

        The gear the car would be in at that speed is the one that puts the
        engine nearest its best torque without going over the limiter, which
        is what the gearbox does when it is left to itself.
        """
        if self.tyre_radius_m <= 0.0:
            return 0.0
        wheel_rpm = speed_ms / self.tyre_radius_m * 60.0 / (2.0 * 3.141592653589793)
        best = 0.0
        for number in range(1, len(self.powertrain.drivetrain.gears) + 1):
            ratio = self.powertrain.drivetrain.ratio_in(number)
            rpm = wheel_rpm * ratio * self.powertrain.drivetrain.final_ratio
            if self.powertrain.engine.limiter_rpm and rpm > self.powertrain.engine.limiter_rpm:
                continue
            torque = self.powertrain.engine.torque_at(rpm)
            force = torque * ratio * self.powertrain.drivetrain.final_ratio / self.tyre_radius_m
            best = max(best, force)
        return best


#: The vocabulary word the cars use for the ride height adjustment. The tab
#: alone is not enough: the same tab holds the springs, the bars and the
#: packers, and it is the ride height that moves the aero.
RIDE_HEIGHT_PREFIX = "ROD_LENGTH"

#: How close to a whole power of ten a ratio of units has to be to count as
#: one. The game writes its units as powers of ten, so a ratio that is not
#: one is not a unit conversion at all.
POWER_OF_TEN_TOLERANCE = 1e-6


def axle_of_ride_height(key: str) -> str | None:
    """Which axle a ride height adjustment belongs to, or None if it is not one.

    The corner codes are the same on every car -- the side first, then the
    axle -- so the axle can be read from the key without a list of names.
    """
    name = key.strip().upper()
    if not name.startswith(RIDE_HEIGHT_PREFIX):
        return None
    for code, axle in (("LF", "front"), ("RF", "front"), ("LR", "rear"), ("RR", "rear")):
        if name.endswith(code):
            return axle
    return None


def rod_scale_m(declared: dict[str, float], physical: dict[str, float]) -> float | None:
    """How much one unit of the ride height adjustment moves the car, in metres.

    The car declares its rod length in metres, in its own suspension file.
    The setup gives the same quantity in a unit it never names. The game's
    default setup reproduces the declared rod length, so the ratio between
    the two is the unit -- but only a ratio that is a whole power of ten is
    a unit at all, and only when every corner the car declares agrees.

    `physical` holds the setup's own value for each corner, already read in
    the units the car declares. A car whose corners disagree, or whose ratio
    is not a power of ten, has not given an answer, and None is returned: a
    scale this project guessed would put the wrong height on the car.

    Two corners have to agree before the scale is accepted. One corner is a
    coincidence -- a driver who happened to set one corner, a car assembled
    away from the default -- and two corners landing on the same power of ten
    is what makes it a unit rather than an accident.
    """
    scales: list[float] = []
    for axle, rod in declared.items():
        if rod == 0.0:
            continue
        for key, value in physical.items():
            if axle_of_ride_height(key) != axle or value == 0.0:
                continue
            ratio = abs(rod / value)
            if ratio <= 0.0:
                continue
            exponent = math.log10(ratio)
            if abs(exponent - round(exponent)) > POWER_OF_TEN_TOLERANCE:
                return None
            scales.append(ratio)
    if len(scales) < 2:
        return None
    first = scales[0]
    for scale in scales[1:]:
        if abs(scale / first - 1.0) > 1e-6:
            return None
    return first


def wing_angles(spec: CarSpec, setup: SetupValues | None) -> dict[str, float]:
    """The angle of attack of each wing, for a setup.

    The car names its wings in its aero file and its setup file with the
    same names, so a wing the setup offers an adjustment for takes that
    adjustment's value, and a wing it does not keeps the angle its aero file
    declares.
    """
    angles: dict[str, float] = {}
    for wing in spec.aero.wings:
        angle = wing.angle_deg
        if setup is not None and spec.has(wing.section):
            parameter = spec.parameter(wing.section)
            stored = setup.get(wing.section)
            if stored is not None:
                angle = parameter.to_physical(stored)
        angles[wing.section] = angle
    return angles


def wing_heights(
    spec: CarSpec,
    setup: SetupValues | None,
    measured: dict[str, float] | None = None,
) -> dict[str, float]:
    """How far each wing sits from the ground, for a setup.

    A ride height the log carries is the ground truth for how the car sat.
    A wing that sits ahead of the centre reads the front ride height, and a
    wing behind reads the rear, because that is the height of the ground
    under the axle it hangs off. A wing the height cannot be placed on is
    left out, because a height that is invented is worse than none.
    """
    heights: dict[str, float] = {}
    for wing in spec.aero.wings:
        if not wing.height_lift.points or measured is None:
            continue
        axle = "front" if wing.position_m[2] > 0.0 else "rear"
        height = measured.get(axle)
        if height is not None:
            heights[wing.section] = height
    return heights


def ride_height_of(
    spec: CarSpec,
    setup: SetupValues | None,
    axle: str,
    measured: dict[str, float] | None = None,
) -> float | None:
    """The ride height one axle runs at, for a setup, when it can be placed.

    The ride height the setup offers is the rod length, and the car's own
    geometry says what a step of it does: the height the log carries moves
    one millimetre for one millimetre the rod moves, because the rod is a
    direct pushrod. Where the height cannot be placed, None is the answer.
    """
    if measured is None:
        return None
    rod_parameters = [
        parameter
        for parameter in spec.parameters.values()
        if parameter.tab.upper() == "SUSPENSION"
        and "rod" in parameter.name.lower()
        and (parameter.key.endswith("LF") or parameter.key.endswith("LR"))
    ]
    if not rod_parameters:
        return None
    step = rod_parameters[0].step
    if step <= 0.0:
        return None
    return measured.get(axle)


def declared_rod_lengths(spec: CarSpec, read_data) -> dict[str, float]:
    """The rod length each axle is assembled at, in metres, from the car's files.

    The car writes it in its own suspension file, one section per axle. A car
    that does not write it has not said what its rod length is, and gives an
    empty answer rather than a zero.
    """
    text = read_data("suspensions.ini")
    if not text:
        return {}
    rods: dict[str, float] = {}
    for section in read_ini(text):
        name = section.name.upper()
        if name not in ("FRONT", "REAR"):
            continue
        value = section.get_float("ROD_LENGTH")
        if value is not None:
            rods["front" if name == "FRONT" else "rear"] = value
    return rods


def read_vehicle(paths: AcPaths, car_id: str) -> Vehicle:
    """Read the car the time layer works on, out of the game's own files."""
    spec = read_car(paths.install_root, car_id)

    def read_data(name: str) -> str | None:
        return read_car_file(paths.install_root, car_id, name)

    powertrain = read_powertrain(read_data)
    tyres = read_tyres(read_data)

    radius = 0.0
    for tyre in tyres:
        if tyre.axle == "rear" and tyre.radius_m > 0.0:
            radius = tyre.radius_m
    if radius <= 0.0:
        for tyre in tyres:
            if tyre.radius_m > 0.0:
                radius = tyre.radius_m

    return Vehicle(
        car_id=car_id,
        mass_kg=spec.mass_kg or 0.0,
        aero=spec.aero,
        powertrain=powertrain,
        tyre_radius_m=radius,
        tyres=tyres,
        rod_length_m=declared_rod_lengths(spec, read_data),
    )
