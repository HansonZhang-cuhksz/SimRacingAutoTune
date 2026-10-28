from __future__ import annotations

from dataclasses import dataclass

from .ini import read_ini
from .tables import Table, read_table


@dataclass(frozen=True)
class Engine:
    """The engine the car declares: what it makes against how fast it turns.

    The curve is the car's own file, read as the engine speed against the
    torque at the wheels' side of the clutch.
    """

    torque_nm: Table
    limiter_rpm: float
    idle_rpm: float

    def torque_at(self, rpm: float) -> float:
        """The torque the engine makes at an engine speed."""
        return self.torque_nm.at(rpm)


@dataclass(frozen=True)
class Drivetrain:
    """The gears the car declares."""

    drive_type: str
    gear_count: int
    gears: tuple[float, ...]
    final_ratio: float

    def ratio_in(self, gear: int) -> float:
        """The ratio of one gear, counting from one.

        A gear the car does not declare is the first gear, which is what a
        gear number outside the range means in practice.
        """
        if not self.gears:
            return 1.0
        index = min(max(gear, 1), len(self.gears)) - 1
        return self.gears[index]


@dataclass(frozen=True)
class Brakes:
    """The brakes the car declares."""

    max_torque_nm: float
    front_share: float

    @property
    def rear_share(self) -> float:
        """The share of the braking the rear axle carries."""
        return max(0.0, 1.0 - self.front_share)


@dataclass(frozen=True)
class Powertrain:
    """Everything the car declares about how it drives and stops."""

    engine: Engine
    drivetrain: Drivetrain
    brakes: Brakes


def read_powertrain(read_file) -> Powertrain:
    """The engine, the gears and the brakes, read from the car's own files.

    `read_file` is given the name of a data file and returns its text, or
    None when the car does not have it.
    """
    engine_text = read_file("engine.ini")
    curve = Table()
    limiter = 0.0
    idle = 0.0
    if engine_text:
        for section in read_ini(engine_text):
            if section.name.upper() == "HEADER":
                curve = read_table(read_file(section.get("POWER_CURVE", "") or ""))
            if section.name.upper() == "ENGINE_DATA":
                limiter = section.get_float("LIMITER", 0.0) or 0.0
                idle = section.get_float("MINIMUM", 0.0) or 0.0

    drive_type = ""
    gears: tuple[float, ...] = ()
    final_ratio = 1.0
    gear_count = 0
    drivetrain_text = read_file("drivetrain.ini")
    if drivetrain_text:
        for section in read_ini(drivetrain_text):
            if section.name.upper() == "TRACTION":
                drive_type = (section.get("TYPE", "") or "").upper()
            if section.name.upper() == "GEARS":
                gear_count = section.get_int("COUNT", 0) or 0
                final_ratio = section.get_float("FINAL", 1.0) or 1.0
                ratios: list[float] = []
                index = 1
                while True:
                    value = section.get_float(f"GEAR_{index}")
                    if value is None:
                        break
                    ratios.append(value)
                    index += 1
                gears = tuple(ratios)

    max_torque = 0.0
    front_share = 0.7
    brakes_text = read_file("brakes.ini")
    if brakes_text:
        for section in read_ini(brakes_text):
            if section.name.upper() == "DATA":
                max_torque = section.get_float("MAX_TORQUE", 0.0) or 0.0
                front_share = section.get_float("FRONT_SHARE", 0.7)
                if front_share is None:
                    front_share = 0.7

    return Powertrain(
        engine=Engine(torque_nm=curve, limiter_rpm=limiter, idle_rpm=idle),
        drivetrain=Drivetrain(
            drive_type=drive_type,
            gear_count=gear_count,
            gears=gears,
            final_ratio=final_ratio,
        ),
        brakes=Brakes(max_torque_nm=max_torque, front_share=front_share),
    )
