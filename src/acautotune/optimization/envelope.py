from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .search import Measurement, SearchSpace, SearchSpaceError, SetupPoint

# A sensitivity envelope: how much one physical unit of each adjustment can
# be worth in lap time, measured from the car itself.
#
# The certificate layer accepts a Lipschitz envelope as a validated document
# and builds lower bounds over every untested setup from it. Until now nothing
# produced such a document: the evidence had to arrive from outside, already
# validated. This module is the generator. It estimates each parameter's
# sensitivity from measured pairs of setups that differ in that parameter
# alone, inflates the estimate by both measurements' confidence radii so the
# noise cannot read as physics, and then tries to refute the result: every
# measurement is held out in turn, the bound it would have received from the
# others is compared with what the car actually did, and a bound that promises
# a lap the car ran faster than promised is discarded.
#
# Only an envelope that survives every held-out check is written with
# validated=true. The check is leave-one-out over the same evidence, so it is
# an empirical gate, not a proof; the document records that, and the
# certificate records the envelope as an assumption of the run.

_EPSILON_S = 1e-9


@dataclass(frozen=True)
class EnvelopeViolation:
    """One held-out measurement the envelope cannot explain."""

    point: SetupPoint
    lower_bound_s: float
    measured_lower_s: float


def _checked_measurements(
    space: SearchSpace, measurements: Iterable[Measurement]
) -> tuple[Measurement, ...]:
    found = tuple(measurements)
    if len(found) < 2:
        raise SearchSpaceError(
            "a sensitivity estimate needs at least two measured setups"
        )
    for measurement in found:
        space.validate(measurement.point)
    if len({measurement.point for measurement in found}) != len(found):
        raise SearchSpaceError("a setup may be measured only once in an envelope")
    return found


def estimate_sensitivities(
    space: SearchSpace,
    measurements: Iterable[Measurement],
    *,
    margin: float = 1.0,
) -> dict[str, float]:
    """Upper-bound each parameter's lap-time sensitivity from measured pairs.

    A pair of setups gives one rise: the absolute lap-time difference,
    inflated by both confidence radii. The rise is shared equally among the
    axes the two setups differ in — each differing axis is assigned the same
    absolute reach, ``rise / |D|`` over its own physical distance — because
    a Lipschitz bound is safe while the weighted reach can pay for every
    measured rise (``sum(s_i * d_i) >= rise`` per pair), and equal sharing
    meets that condition exactly. Giving every axis the whole rise also
    meets it, but the tightness study (`scripts/check_certificate_tightness.py`)
    showed the price: one distant pair inflates every axis it touches, and
    coverage then loosens the certificate instead of tightening it. Equal
    sharing is the least conservative attribution that stays safe, and the
    leave-one-out refutation remains as the empirical backstop.

    Swept adjustments move both corners of an axle together, so their pairs
    differ in two parameters and each corner carries half the rise. A
    parameter with no pair at all has no evidence and the estimate refuses
    rather than inventing a sensitivity for it.
    """
    if margin < 1.0 or not math.isfinite(margin):
        raise SearchSpaceError("the margin must be finite and at least 1")
    found = _checked_measurements(space, measurements)
    candidates: dict[str, list[float]] = {axis.key: [] for axis in space.axes}
    for first in range(len(found)):
        for second in range(first + 1, len(found)):
            before, after = found[first], found[second]
            differing = [
                index
                for index, axis in enumerate(space.axes)
                if before.point.values[index] != after.point.values[index]
            ]
            if not differing:
                continue
            rise = (
                abs(before.mean_lap_s - after.mean_lap_s)
                + before.radius_s
                + after.radius_s
            )
            share = rise / len(differing)
            for index in differing:
                axis = space.axes[index]
                distance = abs(
                    axis.parameter.to_physical(before.point.values[index])
                    - axis.parameter.to_physical(after.point.values[index])
                )
                if distance <= 0.0:
                    continue
                candidates[axis.key].append(share / distance)
    estimates: dict[str, float] = {}
    for axis in space.axes:
        if not candidates[axis.key]:
            raise SearchSpaceError(
                f"no measured pair differs in {axis.key}; the sensitivity "
                "cannot be estimated from this evidence, and none is invented"
            )
        estimates[axis.key] = max(candidates[axis.key]) * margin
    return estimates


def lower_bound_at(
    space: SearchSpace,
    sensitivities: Mapping[str, float],
    anchors: Iterable[Measurement],
    point: SetupPoint,
    *,
    noise_radius_s: float = 0.0,
) -> float:
    """The most optimistic lap time the anchors still allow at `point`.

    Every anchor contributes its own optimistic time minus the weighted
    physical distance; the strongest contributor wins. This is the same bound
    the certificate layer builds region-wide in `bounds.py`, at a single
    point.
    """
    if noise_radius_s < 0.0 or not math.isfinite(noise_radius_s):
        raise SearchSpaceError("the noise radius must be finite and non-negative")
    space.validate(point)
    scaled = {key.upper(): float(value) for key, value in sensitivities.items()}
    if set(scaled) != set(space.keys):
        raise SearchSpaceError("a sensitivity estimate must name every car parameter")
    if any(value < 0.0 or not math.isfinite(value) for value in scaled.values()):
        raise SearchSpaceError("sensitivities must be finite and non-negative")
    target = {
        axis.key: axis.parameter.to_physical(value)
        for axis, value in zip(space.axes, point.values, strict=True)
    }
    best = None
    for anchor in anchors:
        space.validate(anchor.point)
        optimistic = anchor.mean_lap_s - anchor.radius_s - noise_radius_s
        reach = sum(
            scaled[axis.key]
            * abs(
                axis.parameter.to_physical(anchor.point.values[index])
                - target[axis.key]
            )
            for index, axis in enumerate(space.axes)
        )
        bound = optimistic - reach
        if best is None or bound > best:
            best = bound
    if best is None:
        raise SearchSpaceError("a lower bound needs at least one anchor")
    return best


def validate_envelope(
    space: SearchSpace,
    measurements: Iterable[Measurement],
    *,
    margin: float = 1.0,
    noise_radius_s: float = 0.0,
) -> tuple[EnvelopeViolation, ...]:
    """Try to refute the envelope against every measurement in turn.

    Each measurement is held out, the sensitivities are re-estimated from the
    anchors it left behind, and the bound those anchors give it is compared
    with what the car did. Re-estimating per held-out point matters: an
    outlier must not raise the sensitivity and then be cleared by the bound
    its own deviation bought. The bound is a promise that the point is at
    least that slow; a promise the held-out lap broke — the bound sits above
    even the fastest lap time the measurement still allows — refutes the
    envelope. An empty result means every held-out check passed.

    The envelope that ships is estimated from every measurement at once, and
    a maximum over all pairs can only be at least the maximum over any
    subset, so the shipped sensitivities are no smaller than the ones every
    check here ran with: the certificate gets a more conservative envelope
    than the one that survived, never a bolder one.
    """
    found = _checked_measurements(space, measurements)
    violations: list[EnvelopeViolation] = []
    for held_out in found:
        anchors = tuple(
            measurement for measurement in found if measurement is not held_out
        )
        try:
            sensitivities = estimate_sensitivities(
                space, anchors, margin=margin
            )
        except SearchSpaceError as error:
            raise SearchSpaceError(
                f"with {held_out.point.values} held out, the remaining evidence "
                f"cannot estimate a sensitivity ({error}); an envelope cannot call "
                "itself validated against a setup it never checked"
            ) from error
        bound = lower_bound_at(
            space,
            sensitivities,
            anchors,
            held_out.point,
            noise_radius_s=noise_radius_s,
        )
        measured_lower = held_out.mean_lap_s - held_out.radius_s
        if bound > measured_lower + _EPSILON_S:
            violations.append(
                EnvelopeViolation(held_out.point, bound, measured_lower)
            )
    return tuple(violations)


def build_envelope(
    space: SearchSpace,
    measurements: Iterable[Measurement],
    *,
    track_id: str,
    driver: str,
    noise_radius_s: float = 0.0,
    margin: float = 1.0,
) -> dict[str, object]:
    """Estimate, refute and package a sensitivity envelope document.

    The document carries validated=true only because every held-out check in
    this evidence passed; a refuted estimate is an error and no document is
    produced. The check is empirical: it says the envelope is consistent with
    everything measured, not that it is proven for what was not.
    """
    if not track_id:
        raise SearchSpaceError("an envelope must name the track it was measured on")
    if not driver:
        raise SearchSpaceError("an envelope must name the driver it was measured with")
    if noise_radius_s < 0.0 or not math.isfinite(noise_radius_s):
        raise SearchSpaceError("the noise radius must be finite and non-negative")
    found = _checked_measurements(space, measurements)
    sensitivities = estimate_sensitivities(space, found, margin=margin)
    violations = validate_envelope(
        space, found, margin=margin, noise_radius_s=noise_radius_s
    )
    if violations:
        worst = max(
            violations, key=lambda item: item.lower_bound_s - item.measured_lower_s
        )
        raise SearchSpaceError(
            f"the fitted envelope is refuted by a held-out measurement: at "
            f"{worst.point.values} it promises {worst.lower_bound_s:.3f} s at best, "
            f"and the car lapped {worst.measured_lower_s:.3f} s at fastest"
        )
    return {
        "validated": True,
        "car_id": space.car_id,
        "track_id": track_id,
        "driver": driver,
        "sensitivities": sensitivities,
        "noise_radius_s": noise_radius_s,
        "method": (
            "max inflated pair slope, leave-one-out validated against the same "
            "measurements; empirical, not proven for untested setups"
        ),
        "evidence": {
            "measurements": len(found),
            "margin": margin,
        },
    }


def read_evidence_measurements(
    path: Path,
    *,
    space: SearchSpace,
    car_id: str,
    track_id: str,
    driver: str,
) -> tuple[Measurement, ...]:
    """Read the measurements an optimize run recorded, with identity checks.

    The evidence file names the car, the track and the driver it belongs to;
    an envelope is only as transferable as those three, so a mismatched file
    is refused before its numbers are read.
    """
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SearchSpaceError(f"cannot read optimization evidence: {error}") from error
    if not isinstance(document, dict):
        raise SearchSpaceError("the optimization evidence must be a JSON object")
    for name, expected in (("car_id", car_id), ("track_id", track_id), ("driver", driver)):
        if document.get(name) != expected:
            raise SearchSpaceError(f"the evidence must name {name}={expected!r}")
    raw = document.get("measurements")
    if not isinstance(raw, list) or not raw:
        raise SearchSpaceError("the evidence holds no measurements")
    found: list[Measurement] = []
    for entry in raw:
        try:
            point = SetupPoint(tuple(float(value) for value in entry["point"]))
            space.validate(point)
            found.append(
                Measurement(
                    point,
                    float(entry["mean_lap_s"]),
                    float(entry["radius_s"]),
                    int(entry["laps"]),
                    float(entry["confidence"]),
                )
            )
        except (KeyError, TypeError, ValueError) as error:
            raise SearchSpaceError(
                f"the evidence holds a malformed measurement: {error}"
            ) from error
    return tuple(found)


# A sweep is the densest evidence there is for one adjustment: several values
# with everything else held still. The atlas keeps each point's steady laps
# and, for sweeps recorded since the envelope generator existed, the stored
# values the car ran. Rebuilding a point into a full setup costs that pair of
# records; without them the point cannot say what the other parameters held,
# and a setup point that cannot name its own parameters is not evidence.

def measurements_from_sweep(
    space: SearchSpace,
    sweep,
    *,
    driver: str,
) -> tuple[tuple[Measurement, ...], tuple[str, ...]]:
    """Rebuild the measured setups of one recorded sweep.

    A point is left out, with a note saying why, when the record cannot say
    what setup was in the car, when it has too few steady laps to price, when
    the driver is not the one this envelope is for, or when the rebuilt setup
    is not on this run's search grid.
    """
    from ..diagnosis.atlas import SweepRecord
    from ..diagnosis.pace import standard_error
    from .telemetry import MIN_STEADY_LAPS, SIGNIFICANCE_RADIUS

    if not isinstance(sweep, SweepRecord):
        raise SearchSpaceError("a sweep record is required")
    if not sweep.driver:
        return (), (
            f"the sweep of {sweep.parameter} from {sweep.measured_at} does not say "
            "who drove it, so it is not evidence for any driver",
        )
    if sweep.driver != driver:
        return (), (
            f"the sweep of {sweep.parameter} from {sweep.measured_at} was driven by "
            f"{sweep.driver}, not {driver}",
        )
    if not sweep.base:
        return (), (
            f"the sweep of {sweep.parameter} from {sweep.measured_at} does not say "
            "what setup it started from, so its points cannot be rebuilt",
        )

    found: list[Measurement] = []
    notes: list[str] = []
    for point in sweep.points:
        label = f"{sweep.parameter} = {point.value:g} of the sweep from {sweep.measured_at}"
        if not point.stored:
            notes.append(f"{label} does not say what setup it ran, so it is left out")
            continue
        if len(point.steady_laps) < MIN_STEADY_LAPS:
            notes.append(
                f"{label} has {len(point.steady_laps)} steady laps, fewer than the "
                f"{MIN_STEADY_LAPS} a measurement needs, so it is left out"
            )
            continue
        values = {**sweep.base, **point.stored}
        try:
            built = space.point(values)
        except SearchSpaceError as error:
            notes.append(f"{label} is left out: {error}")
            continue
        mean = sum(point.steady_laps) / len(point.steady_laps)
        radius = SIGNIFICANCE_RADIUS * standard_error(point.steady_laps)
        found.append(
            Measurement(
                built,
                mean,
                radius,
                len(point.steady_laps),
                0.95,
            )
        )
    return tuple(found), tuple(notes)


def merge_measurements(
    *groups: Iterable[Measurement],
) -> tuple[tuple[Measurement, ...], tuple[str, ...]]:
    """Join measurement sets, keeping the first of each duplicated setup.

    The same setup appears in more than one source routinely: a sweep
    includes the value the car was already on, and an optimize run measures
    the baseline. The first group wins, and every dropped duplicate is named
    in a note rather than silently discarded.
    """
    kept: dict[SetupPoint, Measurement] = {}
    notes: list[str] = []
    for group in groups:
        for measurement in group:
            if measurement.point in kept:
                notes.append(
                    f"{measurement.point.values} was measured more than once; "
                    "the first measurement is kept"
                )
                continue
            kept[measurement.point] = measurement
    return tuple(kept.values()), tuple(notes)


def certifiable_epsilon(
    space: SearchSpace,
    measurements: Iterable[Measurement],
    sensitivities: Mapping[str, float],
    *,
    noise_radius_s: float = 0.0,
) -> float | None:
    """The smallest epsilon the measured evidence can already certify.

    With the envelope pricing every unmeasured setup, one region bound covers
    the whole remaining grid, so the certificate hangs on one number: the
    gap between the incumbent's slowest plausible lap and the bound's promise
    about the untested. That gap *is* the smallest epsilon a run holding this
    envelope could claim. None when there is nothing measured to certify.
    """
    from .bounds import lipschitz_region_bounds
    from .search import certify

    found = tuple(measurements)
    if not found:
        return None
    for measurement in found:
        space.validate(measurement.point)
    regions = lipschitz_region_bounds(
        space, found, sensitivities, noise_radius_s=noise_radius_s
    )
    confidence = min(measurement.confidence for measurement in found)
    certificate = certify(
        space,
        found,
        regions,
        epsilon_s=0.0,
        confidence=confidence,
    )
    if certificate.certified:
        return 0.0
    if certificate.remaining_lower_bound_s is None:
        return None
    gap = (
        certificate.incumbent_upper_s - certificate.remaining_lower_bound_s
    )
    return max(0.0, gap)
