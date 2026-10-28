from __future__ import annotations

from dataclasses import dataclass

from .ini import find_section, read_ini
from .tables import Table, read_table


@dataclass(frozen=True)
class Tyre:
    """One tyre the car declares, on one axle.

    ``performance_curve`` is the car's own table of how much grip the tyre
    has against its temperature: the car writes the curve it uses for its
    compound, and it is the only statement the car makes about how the grip
    of this compound depends on how hot it is.
    """

    axle: str
    compound: str
    radius_m: float
    width_m: float
    ideal_pressure: float | None
    static_pressure: float | None
    reference_load_n: float
    dy0: float
    dy1: float
    performance_curve: Table = Table()


def read_tyres(read_file) -> tuple[Tyre, ...]:
    """The tyres the car declares, read from the car's own file.

    `read_file` is given the name of a data file and returns its text, or
    None when the car does not have it.

    The compound sections are `[FRONT]` and `[REAR]` for the first compound,
    `[FRONT_1]` and `[REAR_1]` for the next, and the thermal sections carry
    the same suffix: `[THERMAL_FRONT]` belongs with `[FRONT]`. The suffix is
    what pairs them, and the pairing matters: a curve read off the wrong
    compound would put the wrong grip on the wrong tyre.
    """
    text = read_file("tyres.ini")
    if not text:
        return ()
    sections = read_ini(text)

    tyres: list[Tyre] = []
    index = 0
    while True:
        suffix = "" if index == 0 else f"_{index}"
        front = find_section(sections, f"FRONT{suffix}")
        rear = find_section(sections, f"REAR{suffix}")
        if front is None and rear is None:
            break
        thermal_front = find_section(sections, f"THERMAL_FRONT{suffix}")
        thermal_rear = find_section(sections, f"THERMAL_REAR{suffix}")
        for axle, section, thermal in (
            ("front", front, thermal_front),
            ("rear", rear, thermal_rear),
        ):
            if section is None:
                continue
            curve = Table()
            if thermal is not None:
                curve = read_table(read_file(thermal.get("PERFORMANCE_CURVE", "") or ""))
            tyres.append(
                Tyre(
                    axle=axle,
                    compound=section.get("NAME", f"compound {index}") or f"compound {index}",
                    radius_m=section.get_float("RADIUS", 0.0) or 0.0,
                    width_m=section.get_float("WIDTH", 0.0) or 0.0,
                    ideal_pressure=section.get_float("PRESSURE_IDEAL"),
                    static_pressure=section.get_float("PRESSURE_STATIC"),
                    reference_load_n=section.get_float("FZ0", 0.0) or 0.0,
                    dy0=section.get_float("DY0", 0.0) or 0.0,
                    dy1=section.get_float("DY1", 0.0) or 0.0,
                    performance_curve=curve,
                )
            )
        index += 1

    return tuple(tyres)
