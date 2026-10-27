"""What the damper was doing, sorted into the bands the car declares.

A damper is read by velocity, not by distance: the same twenty millimetres of
travel is a different damper depending on whether it took a second or a
twentieth of a second. So this layer measures the rate the travel moves at and
sorts the samples into bands, and the bands are the car's own: `suspensions.ini`
writes the velocity at which the fast branch of the damper begins, for bump and
for rebound, on each axle. A car that writes no boundary has one band per
direction, and the histogram says that instead of inventing a boundary.

Four things are refused rather than assumed:

* a corner channel that turns out to hold the same series on all four corners
  is the default corner repeated, and one value repeated four times is not four
  corners of data;
* a rate the channel cannot show is not a measurement. The travel is written to
  a fixed number of decimal places, so the smallest rate this log can show is
  one step of the channel over the window. A boundary within a few steps of zero
  cannot be told from that, and the band is refused;
* a corner in the air is left out, because a wheel that left the road on a kerb
  says more about how the driver treats a kerb than about the car. The samples
  that are left out are counted, so the reader can see how much of the lap the
  measure rests on;
* a channel that reads zero on every sample claims nothing. The bump stop, the
  spring force and the damper force come from the patch's own physics, and when
  the car runs the game's physics they are flat at zero, which is not the same as
  the stop never being used.

The direction is taken from the data, not from the channel's name: the travel
rises as the ride height on the same axle falls, so a rising travel is the
suspension compressing, which is bump, and a falling travel is the wheel
returning, which is rebound. That was checked on a real session and is recorded
in `docs/decisions/ADR-0013-the-damper-bands-come-from-the-cars-own-declaration.md`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..ac.cars import DamperZone
from .features import WHEEL_OFF_ROAD_N, Lap, corner_columns, is_constant_across_corners
from .ingest import TelemetryLog

#: The axle each corner code belongs to, in the game's wheel order.
CORNER_AXLE = {"FL": "front", "FR": "front", "RL": "rear", "RR": "rear"}

#: The two directions a damper works in, named by the word the car puts in its key.
BUMP = "bump"
REBOUND = "rebound"

#: The two branches. The one above the boundary is the car's own word, since it
#: writes `DAMP_FAST_BUMP`; the one below it is the plain `DAMP_BUMP` branch,
#: which is what a mechanic calls the slow end.
SLOW = "slow"
FAST = "fast"

#: The window over which the rate of travel is taken. A single sample carries one
#: step of the channel, which is noise, so the rate is taken across a window, and
#: the window is lengthened when the boundary is finer than the channel.
SMOOTH_SAMPLES = 5

#: How many times finer the channel's own step has to be than a band boundary
#: before that band can be told from the noise.
RESOLUTION_MARGIN = 10

#: The longest window worth using. Beyond it the log is too coarse for the
#: boundary this car declares, and the band is refused rather than guessed.
MAX_WINDOW_SAMPLES = 40


class DamperError(RuntimeError):
    """Raised when the damper bands cannot be measured from what this log holds."""


@dataclass(frozen=True)
class DamperBand:
    """One band of the damper's curve, and the part of the lap this corner spent in it."""

    name: str
    samples: int
    share: float
    longest_run_s: float
    boundary_m_s: float | None = None


@dataclass(frozen=True)
class CornerDamper:
    """What one corner's damper was doing over the samples worth measuring."""

    corner: str
    measured_samples: int
    unresolved_samples: int
    airborne_samples: int
    bands: tuple[DamperBand, ...]
    peak_m_s: float
    bump_stop_samples: int | None
    notes: tuple[str, ...] = ()

    def band(self, name: str) -> DamperBand | None:
        for band in self.bands:
            if band.name == name:
                return band
        return None


@dataclass(frozen=True)
class DamperHistogram:
    """The samples of one lap, sorted into the bands this car declares."""

    lap: int | None
    window_samples: int
    resolution_m_s: float
    corners: tuple[CornerDamper, ...]
    zones: tuple[DamperZone, ...] = ()
    notes: tuple[str, ...] = ()

    def corner(self, corner: str) -> CornerDamper | None:
        for entry in self.corners:
            if entry.corner == corner:
                return entry
        return None

    def axle_share(self, axle: str, band_name: str) -> float | None:
        """The two corners of one axle together, as a share of the samples measured.

        A band this car declares but this lap never visits is zero, which is a
        measurement and not an absence: the falsifier a rule carries is often
        exactly the statement that the rate never reached the boundary. A
        direction this car does not declare a boundary for has no band, so its
        share is left unset rather than written as zero.
        """
        direction = band_name.split()[-1]
        if boundary_of(self.zones, axle, direction) is None:
            return None

        corners = [entry for entry in self.corners if CORNER_AXLE[entry.corner] == axle]
        samples = sum(entry.measured_samples for entry in corners)
        if not samples:
            return None
        in_band = sum(
            band.samples
            for entry in corners
            if (band := entry.band(band_name)) is not None
        )
        return in_band / samples


def travel_columns(log: TelemetryLog) -> tuple[str, ...]:
    """The four per-corner travel columns, or none when the group is not four corners of data."""
    columns = corner_columns(log, "damper_travel")
    if not columns or is_constant_across_corners(log, columns):
        return ()
    return tuple(columns)


def why_not_measured(log: TelemetryLog) -> str | None:
    """Why the damper bands cannot be measured from this log, or None when they can."""
    columns = corner_columns(log, "damper_travel")
    if not columns:
        return (
            "the log has no damper travel for the four corners; the bridge writes it as "
            "damper_travel_FL, damper_travel_FR, damper_travel_RL and damper_travel_RR"
        )
    if is_constant_across_corners(log, list(columns)):
        return (
            "the damper travel channel holds the same series on all four corners, so it is "
            "the default corner repeated rather than four corners of data"
        )
    return None


def channel_step(log: TelemetryLog, column: str) -> float | None:
    """The smallest change this channel can show, measured from what it holds.

    The step is read out of the values rather than supposed: a channel written to
    four decimal places moves by one ten-thousandth, and a channel written to more
    decimals moves by less. A channel that never changes has no step, and no rate
    can be measured from it.
    """
    values = [float(value) for value in log.column(column) if value is not None]
    if len(values) < 2:
        return None
    steps = {
        abs(values[index] - values[index - 1])
        for index in range(1, len(values))
        if abs(values[index] - values[index - 1]) > 1e-12
    }
    return min(steps) if steps else None


def window_for(step_m: float, sample_hz: float, narrowest_boundary_m_s: float | None) -> int:
    """How many samples the rate has to be taken across for this boundary to be resolvable."""
    if narrowest_boundary_m_s is None or sample_hz <= 0:
        return SMOOTH_SAMPLES
    needed = math.ceil(RESOLUTION_MARGIN * step_m * sample_hz / narrowest_boundary_m_s)
    window = max(SMOOTH_SAMPLES, needed)
    if window > MAX_WINDOW_SAMPLES:
        raise DamperError(
            f"the channel moves by {step_m:.6f} m, which resolves a rate to "
            f"{step_m * sample_hz:.4f} m/s: that is not fine enough to tell a band boundary "
            f"at {narrowest_boundary_m_s:.4f} m/s. The window needed is {needed} samples, "
            f"past the {MAX_WINDOW_SAMPLES} this tool will use."
        )
    return window


def boundary_of(zones: tuple[DamperZone, ...], axle: str, direction: str) -> DamperZone | None:
    """The band boundary this car declares for one axle and one direction."""
    for zone in zones:
        if zone.axle == axle and zone.direction == direction:
            return zone
    return None


def band_name(zone: DamperZone | None, direction: str, rate_m_s: float) -> str:
    """The band a measured rate falls into, named by the car's own declaration."""
    if zone is None:
        return direction
    if rate_m_s >= zone.boundary_m_s:
        return f"{FAST} {direction}"
    return f"{SLOW} {direction}"


def histogram(
    log: TelemetryLog,
    lap: Lap | None,
    zones: tuple[DamperZone, ...],
    window: int | None = None,
) -> DamperHistogram:
    """Sort one lap's samples into the bands this car declares, corner by corner.

    `lap` may be None, which measures the whole session as one block.
    """
    columns = travel_columns(log)
    if not columns:
        raise DamperError(why_not_measured(log) or "the log has no damper travel channel")

    step = None
    for column in columns:
        measured_step = channel_step(log, column)
        if measured_step is not None and (step is None or measured_step > step):
            step = measured_step
    if step is None:
        raise DamperError(
            "the damper travel channel holds no variation in this log, so the rate the "
            "travel moves at cannot be measured from it"
        )

    boundaries = [zone.boundary_m_s for zone in zones]
    # A boundary at zero is kept as the car's declaration but cannot set the
    # window: every rate is above it, so the window has to be chosen from the
    # boundaries that are finer than the channel and worth resolving.
    resolvable = [value for value in boundaries if value > 0.0]
    hz = log.sample_hz
    if hz <= 0:
        raise DamperError("the log has no rate, so the rate of travel cannot be measured")
    if window is None:
        window = window_for(step, hz, min(resolvable) if resolvable else None)
    floor = step * hz / window

    load_columns = corner_columns(log, "load")
    stop_columns = corner_columns(log, "bumpstop")
    stops_claimed = any(
        value is not None and float(value) > 0
        for column in stop_columns
        for value in log.column(column)
    )

    start = lap.start_row if lap is not None else 0
    end = min(lap.end_row + 1, len(log.rows)) if lap is not None else len(log.rows)

    notes = []
    undivided = [
        f"{axle} {direction}"
        for axle in ("front", "rear")
        for direction in (BUMP, REBOUND)
        if boundary_of(zones, axle, direction) is None
    ]
    if undivided:
        notes.append(
            "this car declares no velocity boundary for "
            + ", ".join(undivided)
            + ", so the histogram does not divide those directions and reports them as "
            "one band each"
        )
    at_zero = [
        f"{zone.axle} {zone.direction}" for zone in zones if zone.boundary_m_s == 0.0
    ]
    if at_zero:
        notes.append(
            "this car declares the branch boundary at 0.0 for "
            + ", ".join(at_zero)
            + ", so the whole of those directions is that branch and every sample in "
            "them reads as it"
        )
    if stop_columns and not stops_claimed:
        notes.append(
            "the bump stop channel reads zero on every sample, so nothing is claimed about "
            "the stops: the car runs the game's physics, and the patch's own channels are "
            "flat at zero"
        )
    if not load_columns:
        notes.append(
            "this log has no wheel load, so no sample was set aside as a corner in the air"
        )

    corners = []
    for index, column in enumerate(columns):
        corner = column.rsplit("_", 1)[1]
        axle = CORNER_AXLE[corner]
        travel = log.column(column)
        loads = log.column(load_columns[index]) if load_columns else []
        stops = log.column(stop_columns[index]) if stop_columns else []

        counts: dict[str, int] = {}
        longest: dict[str, int] = {}
        current_band: str | None = None
        run = 0
        measured = 0
        unresolved = 0
        airborne = 0
        peak = 0.0
        stop_samples = 0

        for row in range(max(start, window), end):
            value = travel[row]
            earlier = travel[row - window]
            if value is None or earlier is None:
                continue
            if loads and loads[row] is not None and float(loads[row]) < WHEEL_OFF_ROAD_N:
                airborne += 1
                current_band = None
                run = 0
                continue
            rate = (float(value) - float(earlier)) * hz / window
            if abs(rate) <= floor:
                unresolved += 1
                current_band = None
                run = 0
                continue
            measured += 1
            direction = BUMP if rate > 0 else REBOUND
            name = band_name(boundary_of(zones, axle, direction), direction, abs(rate))
            counts[name] = counts.get(name, 0) + 1
            run = run + 1 if current_band == name else 1
            current_band = name
            longest[name] = max(longest.get(name, 0), run)
            peak = max(peak, abs(rate))
            if stops and stops[row] is not None and float(stops[row]) > 0:
                stop_samples += 1

        bands = []
        for name in sorted(counts):
            zone = boundary_of(zones, axle, name.split()[-1])
            bands.append(
                DamperBand(
                    name=name,
                    samples=counts[name],
                    share=counts[name] / measured if measured else 0.0,
                    longest_run_s=longest[name] / hz,
                    boundary_m_s=zone.boundary_m_s if zone is not None else None,
                )
            )
        corners.append(
            CornerDamper(
                corner=corner,
                measured_samples=measured,
                unresolved_samples=unresolved,
                airborne_samples=airborne,
                bands=tuple(bands),
                peak_m_s=peak,
                bump_stop_samples=stop_samples if stops_claimed else None,
            )
        )

    return DamperHistogram(
        lap=lap.number if lap is not None else None,
        window_samples=window,
        resolution_m_s=floor,
        corners=tuple(corners),
        zones=tuple(zones),
        notes=tuple(notes),
    )
