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

    A pair of setups that differs in exactly one parameter gives one slope
    candidate: the absolute lap-time difference, inflated by both confidence
    radii, over the physical distance between the two stored values. The
    largest candidate wins, scaled by `margin`. The radii are added because a
    Lipschitz constant must cover the true slope, and the measured difference
    can fall short of it by the noise on both points. A parameter with no
    measured pair has no evidence and the estimate refuses rather than
    inventing a sensitivity for it.
    """
    if margin < 1.0 or not math.isfinite(margin):
        raise SearchSpaceError("the margin must be finite and at least 1")
    found = _checked_measurements(space, measurements)
    width = len(space.axes)
    estimates: dict[str, float] = {}
    for index, axis in enumerate(space.axes):
        candidates: list[float] = []
        for first in range(len(found)):
            for second in range(first + 1, len(found)):
                before, after = found[first], found[second]
                if before.point.values[index] == after.point.values[index]:
                    continue
                if any(
                    before.point.values[other] != after.point.values[other]
                    for other in range(width)
                    if other != index
                ):
                    continue
                distance = abs(
                    axis.parameter.to_physical(before.point.values[index])
                    - axis.parameter.to_physical(after.point.values[index])
                )
                if distance <= 0.0:
                    continue
                rise = (
                    abs(before.mean_lap_s - after.mean_lap_s)
                    + before.radius_s
                    + after.radius_s
                )
                candidates.append(rise / distance)
        if not candidates:
            raise SearchSpaceError(
                f"no measured pair differs only in {axis.key}; the sensitivity "
                "cannot be estimated from this evidence, and none is invented"
            )
        estimates[axis.key] = max(candidates) * margin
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
