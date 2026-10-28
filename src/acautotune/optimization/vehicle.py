from __future__ import annotations

from dataclasses import dataclass

from ..ac.aero import Aero
from ..ac.cars import CarSpec, read_car, read_car_file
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

    def downforce_n(self, speed_ms: float, angles: dict[str, float]) -> float:
        """The force the car is pushed down by, at a speed.

        A wing the car does not declare at that angle is left out, so a
        change to one wing does not invent a change to another.
        """
        return self.aero.downforce_n(speed_ms, angles)

    def drag_n(self, speed_ms: float, angles: dict[str, float]) -> float:
        """The force the car is pushed back by, at a speed."""
        return self.aero.drag_n(speed_ms, angles)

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
    )
