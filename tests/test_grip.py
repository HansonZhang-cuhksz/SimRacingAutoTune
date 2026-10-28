"""Tests for what the grip measure says, and what it refuses to say.

The grip is the sideways force over the load, on the samples where the car
was cornering hard. It is the number the cornering limit is built on, and the
number a sweep compares two pressure settings by, so it has to be measured
rather than inferred.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.tables import Table
from acautotune.optimization.grip import GripError, measure
from acautotune.telemetry.ingest import TelemetryLog

COLUMNS = [
    "speed_kmh",
    "acc_g_0",
    "load_FL",
    "load_FR",
    "load_RL",
    "load_RR",
]

MASS = 1300.0
GRAVITY = 9.81


def _log(
    lat_g: float,
    load_each: float,
    rows: int = 10,
    speeds: float = 150.0,
    extra: dict[str, list[float | None]] | None = None,
) -> TelemetryLog:
    columns = list(COLUMNS)
    body: dict[str, list[float | None]] = {
        "speed_kmh": [speeds] * rows,
        "acc_g_0": [lat_g] * rows,
        "load_FL": [load_each] * rows,
        "load_FR": [load_each] * rows,
        "load_RL": [load_each] * rows,
        "load_RR": [load_each] * rows,
    }
    for name, values in (extra or {}).items():
        columns.append(name)
        body[name] = values
    rows_out = [[body[name][index] for name in columns] for index in range(rows)]
    return TelemetryLog(path=Path("synthetic.csv"), columns=columns, rows=rows_out, meta={})


def test_the_grip_is_the_sideways_force_over_the_load() -> None:
    """1.3 g at 1300 kg over 14 300 N of load is 1.16."""
    load_each = 14300.0 / 4.0
    log = _log(lat_g=1.3, load_each=load_each)

    grip = measure(log, MASS)

    expected = MASS * GRAVITY * 1.3 / (load_each * 4.0)
    assert grip.mu == pytest.approx(expected)
    assert grip.mu == pytest.approx(1.16, abs=0.01)
    assert grip.samples == 10
    assert grip.from_the_limit


def test_a_car_going_straight_says_nothing_about_the_grip() -> None:
    """A sample going straight makes no sideways force to divide by, so it is
    not a measurement of anything."""
    log = _log(lat_g=0.1, load_each=3000.0)

    with pytest.raises(GripError):
        measure(log, MASS)


def test_a_slow_car_says_nothing_about_the_grip() -> None:
    """Below the speed at which the wings work, the load is not the load the
    car carries in a corner."""
    log = _log(lat_g=1.3, load_each=3000.0, speeds=30.0)

    with pytest.raises(GripError):
        measure(log, MASS)


def test_the_mass_is_required() -> None:
    """The lateral acceleration is in g and the load is in newtons, and the
    two are only comparable through the mass."""
    log = _log(lat_g=1.3, load_each=3000.0)

    with pytest.raises(ValueError):
        measure(log, 0.0)


def test_the_temperature_is_divided_out_with_the_cars_own_curve() -> None:
    """The car's curve says the tyre makes 0.9 of its grip at 45 degrees, so
    the same sideways force at that temperature is more grip than it looks."""
    rows = 10
    extra = {
        f"tyre_temp_middle_{corner}": [45.0] * rows for corner in ("FL", "FR", "RL", "RR")
    }
    # the same numbers at two temperatures, so only the curve can separate them
    load_each = 3000.0
    cold = _log(lat_g=1.0, load_each=load_each, extra=extra)
    curve = Table(points=((0.0, 0.70), (45.0, 0.90), (80.0, 1.0)))

    grip = measure(cold, MASS, curve)

    raw = MASS * GRAVITY * 1.0 / (load_each * 4.0)
    assert grip.mu == pytest.approx(raw)
    assert grip.mu_corrected == pytest.approx(raw / 0.90)
    assert grip.mu_corrected > grip.mu
    assert grip.temperature_c == (45.0, 45.0)


def test_without_a_curve_no_correction_is_reported() -> None:
    """A correction nobody made is not a correction of zero."""
    log = _log(lat_g=1.3, load_each=3000.0)

    grip = measure(log, MASS)

    assert grip.mu_corrected is None
    assert grip.temperature_c is None


def test_a_curve_without_temperatures_in_the_log_makes_no_correction() -> None:
    log = _log(lat_g=1.3, load_each=3000.0)
    curve = Table(points=((0.0, 0.70), (80.0, 1.0)))

    grip = measure(log, MASS, curve)

    assert grip.mu_corrected is None
    assert any("no correction was made" in note for note in grip.notes)


def test_the_pressure_range_it_ran_at_is_reported() -> None:
    """A grip figure is only comparable with another if the pressures and the
    temperatures were comparable, so they are reported with it."""
    rows = 4
    extra = {
        f"dynamic_pressure_{corner}": [24.0, 24.0, 26.0, 26.0]
        for corner in ("FL", "FR", "RL", "RR")
    }
    log = _log(lat_g=1.3, load_each=3000.0, rows=rows, extra=extra)

    grip = measure(log, MASS)

    assert grip.pressure_psi == (24.0, 26.0)


def test_a_row_of_samples_can_be_measured_on_its_own() -> None:
    """A lap can be measured without the rest of the session."""
    log = _log(lat_g=1.3, load_each=3000.0, rows=10)

    whole = measure(log, MASS)
    partial = measure(log, MASS, rows=[0, 1, 2, 3, 4])

    assert partial.samples == 5
    assert partial.mu == pytest.approx(whole.mu)
