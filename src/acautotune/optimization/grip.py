from __future__ import annotations

from dataclasses import dataclass, field

from ..ac.tables import Table
from ..telemetry.ingest import TelemetryLog

# The grip the tyres actually made.
#
# A lap time says how fast the car went; it does not say how much of the tyre
# was used getting there. The grip does: it is the sideways force the tyres
# made over the load they carried, which is the coefficient the whole of the
# cornering limit is built on.
#
# Two things make the number honest rather than convenient:
#
# * the samples are the ones where the car was actually cornering hard,
#   because a car going straight makes no sideways force to divide by;
# * the temperature is divided out with the car's own curve where the caller
#   gives one, because the grip falls when the tyre is cold and the pressure
#   rises when it is hot, so the two move together and a comparison across a
#   session measures whichever one was not divided out.

#: The gravity of the earth, in metres per second squared.
GRAVITY = 9.81

#: How hard the car has to be cornering, in g, for a sample to say anything
#: about the limit.
CORNERING_G = 0.8

#: How fast it has to be going, in km/h, for the aerodynamic load to be the
#: load the car really carries.
MIN_SPEED_KMH = 70.0


class GripError(RuntimeError):
    """Raised when a log cannot give a grip figure."""


@dataclass(frozen=True)
class Grip:
    """The grip the tyres of one car made, measured from one session.

    `mu` is the sideways force over the load, as a median over the samples.
    `mu_corrected` is the same with the car's own temperature curve divided
    out, which is the number to compare two settings by when the tyres were
    not at the same temperature. It is None when no curve was given, because
    a correction that was not made is not a correction of zero.
    """

    mu: float
    samples: int
    mu_corrected: float | None = None
    temperature_c: tuple[float, float] | None = None
    pressure_psi: tuple[float, float] | None = None
    load_n: tuple[float, float] | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def from_the_limit(self) -> bool:
        """Whether enough samples went into the number to mean anything."""
        return self.samples > 0


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def measure(
    log: TelemetryLog,
    mass_kg: float,
    curve: Table | None = None,
    rows: range | list[int] | None = None,
) -> Grip:
    """The grip one car made in one session, from the log.

    `mass_kg` is the car's own mass, because the lateral acceleration the log
    carries is in g and the load it carries is in newtons, and the two are
    only comparable through the mass.

    `curve` is the car's own table of grip against tyre temperature. Where it
    is given, the temperature is divided out and `mu_corrected` is reported
    as well; where it is not, only the raw figure is, because a correction
    nobody made is not a correction of zero.
    """
    if mass_kg <= 0.0:
        raise ValueError("the grip cannot be measured without the car's mass")

    speed = log.column("speed_kmh")
    lateral = log.column("acc_g_0")
    loads = [log.column(name) for name in ("load_FL", "load_FR", "load_RL", "load_RR")]

    temperatures: list[list[float | None]] = []
    if curve is not None:
        for suffix in ("FL", "FR", "RL", "RR"):
            name = f"tyre_temp_middle_{suffix}"
            if not log.has(name):
                temperatures = []
                break
            temperatures.append(log.column(name))

    pressures: list[list[float | None]] = []
    for suffix in ("FL", "FR", "RL", "RR"):
        name = f"dynamic_pressure_{suffix}"
        if not log.has(name):
            pressures = []
            break
        pressures.append(log.column(name))

    wanted = range(len(log.rows)) if rows is None else rows

    raw: list[float] = []
    corrected: list[float] = []
    seen_temperature: list[float] = []
    seen_pressure: list[float] = []
    seen_load: list[float] = []

    for row in wanted:
        value = speed[row]
        acceleration = lateral[row]
        if value is None or acceleration is None:
            continue
        if value < MIN_SPEED_KMH or abs(acceleration) < CORNERING_G:
            continue
        total = sum(column[row] or 0.0 for column in loads)
        if total <= 0.0:
            continue
        mu = mass_kg * GRAVITY * abs(acceleration) / total
        raw.append(mu)
        seen_load.append(total)

        if pressures:
            seen_pressure.append(sum(column[row] or 0.0 for column in pressures) / 4.0)

        if curve is not None and temperatures:
            temps = [column[row] for column in temperatures]
            if any(temp is None for temp in temps):
                continue
            mean = sum(temps) / 4.0  # type: ignore[arg-type]
            factor = curve.at(mean)
            if factor <= 0.05:
                continue
            seen_temperature.append(mean)
            corrected.append(mu / factor)

    measured = _median(raw)
    if measured is None:
        raise GripError(
            "the log holds no sample where the car was cornering hard enough to "
            "say anything about the grip"
        )

    notes: list[str] = [
        f"{len(raw)} samples above {CORNERING_G:g} g and {MIN_SPEED_KMH:g} km/h",
    ]
    if curve is not None and not corrected:
        notes.append(
            "the car's temperature curve was given but the log does not carry the "
            "tyre temperatures, so no correction was made"
        )

    return Grip(
        mu=measured,
        samples=len(raw),
        mu_corrected=_median(corrected) if corrected else None,
        temperature_c=(
            (min(seen_temperature), max(seen_temperature)) if seen_temperature else None
        ),
        pressure_psi=(
            (min(seen_pressure), max(seen_pressure)) if seen_pressure else None
        ),
        load_n=(min(seen_load), max(seen_load)) if seen_load else None,
        notes=tuple(notes),
    )


def pressures_of(
    log: TelemetryLog,
) -> tuple[tuple[tuple[float, float, float, float], ...], int]:
    """The dynamic pressure of all four tyres at every sample of the log.

    What a sweep needs to know about each point is the pressure the tyres ran
    at, per corner, not a single average over the axle. A sample with any
    corner's pressure missing is not there, and the count that comes back is
    the count of samples that were read.
    """
    columns: list[list[float | None]] = []
    for suffix in ("FL", "FR", "RL", "RR"):
        name = f"dynamic_pressure_{suffix}"
        if not log.has(name):
            return (), 0
        columns.append(log.column(name))

    rows: list[tuple[float, float, float, float]] = []
    for index in range(len(log.rows)):
        values: list[float] = []
        for column in columns:
            value = column[index]
            if value is None:
                break
            values.append(value)
        if len(values) == 4:
            rows.append(tuple(values))  # type: ignore[arg-type]
    return tuple(rows), len(rows)
