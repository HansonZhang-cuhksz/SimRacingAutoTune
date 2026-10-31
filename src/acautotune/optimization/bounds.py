from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import Path

from .search import Measurement, RegionBound, SearchSpace, SearchSpaceError


def _normalise_sensitivities(values: Mapping[str, float]) -> dict[str, float]:
    try:
        normalised = {}
        for key, value in values.items():
            if not isinstance(key, str) or isinstance(value, bool):
                raise TypeError
            normalised[key.upper()] = float(value)
        return normalised
    except (AttributeError, TypeError, ValueError) as error:
        raise SearchSpaceError(
            "Lipschitz sensitivities must use string parameter names and numeric values"
        ) from error


def load_validated_sensitivity_envelope(
    path: Path,
    *,
    car_id: str,
    track_id: str,
    driver: str,
    noise_radius_s: float = 0.0,
) -> dict[str, float]:
    """Read and identify-check a sensitivity envelope for one optimization run.

    `noise_radius_s` is the additional noise allowance this run will subtract
    from every bound. An envelope validated under a larger allowance cannot be
    used with a smaller one: the held-out checks that earned its validated
    flag ran with the larger allowance, and a run that subtracts less noise
    makes stronger promises than were checked.
    """
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SearchSpaceError(f"cannot read sensitivity envelope: {error}") from error
    if not isinstance(document, dict):
        raise SearchSpaceError("the sensitivity envelope must be a JSON object")
    if document.get("validated") is not True:
        raise SearchSpaceError(
            "the sensitivity envelope must declare validated=true; "
            "an unvalidated prior cannot support a certificate"
        )
    for name, expected in (("car_id", car_id), ("track_id", track_id), ("driver", driver)):
        if document.get(name) != expected:
            raise SearchSpaceError(f"the sensitivity envelope must name {name}={expected!r}")
    sensitivities = document.get("sensitivities")
    if not isinstance(sensitivities, dict):
        raise SearchSpaceError(
            "the sensitivity envelope must contain a sensitivities object "
            "mapping every declared parameter to seconds per physical unit"
        )
    validated_noise = document.get("noise_radius_s", 0.0)
    try:
        validated_noise = float(validated_noise)
    except (TypeError, ValueError) as error:
        raise SearchSpaceError(
            "the sensitivity envelope noise radius must be numeric"
        ) from error
    if validated_noise < 0.0 or not math.isfinite(validated_noise):
        raise SearchSpaceError(
            "the sensitivity envelope noise radius must be finite and non-negative"
        )
    if noise_radius_s < 0.0 or not math.isfinite(noise_radius_s):
        raise SearchSpaceError("the noise radius must be finite and non-negative")
    if validated_noise > noise_radius_s:
        raise SearchSpaceError(
            f"the envelope was validated with a noise allowance of "
            f"{validated_noise:.3f} s; a run offering {noise_radius_s:.3f} s makes "
            "stronger promises than were checked"
        )
    return _normalise_sensitivities(sensitivities)


def lipschitz_region_bounds(
    space: SearchSpace,
    measurements: tuple[Measurement, ...],
    sensitivities_s_per_unit: Mapping[str, float],
    *,
    noise_radius_s: float = 0.0,
) -> tuple[RegionBound, ...]:
    """Build conservative bounds from a validated setup sensitivity envelope.

    Each unmeasured grid point gets a lower bound from every measured point:
    ``measured_mean - noise - sum(L_i * physical_distance_i)``. The caller must supply
    an envelope validated for this car, track, driver, and conditions. The
    function never invents a sensitivity or clamps an invalid one.
    """
    if noise_radius_s < 0.0 or not math.isfinite(noise_radius_s):
        raise SearchSpaceError("the noise radius must be finite and non-negative")
    sensitivities = _normalise_sensitivities(sensitivities_s_per_unit)
    if set(sensitivities) != set(space.keys):
        raise SearchSpaceError("a Lipschitz envelope must name every car parameter")
    if any(value < 0.0 or not math.isfinite(value) for value in sensitivities.values()):
        raise SearchSpaceError("Lipschitz sensitivities must be finite and non-negative")
    found = {measurement.point: measurement for measurement in measurements}
    if not found:
        raise SearchSpaceError("a Lipschitz bound needs at least one measurement")
    for measurement in found.values():
        space.validate(measurement.point)
    unexplored = space.candidate_count - len(found)
    if unexplored < 1:
        return ()
    # The largest weighted distance from a measured point to any legal point
    # is attained at one of each axis's endpoints. Taking that distance gives
    # one conservative bound for the entire unmeasured region, without
    # materialising or evaluating the Cartesian product.
    lower = max(
        measurement.mean_lap_s
        - measurement.radius_s
        - noise_radius_s
        - sum(
            sensitivities[axis.key]
            * max(
                abs(axis.parameter.to_physical(axis.stored_values[0]) - measured_physical),
                abs(axis.parameter.to_physical(axis.stored_values[-1]) - measured_physical),
            )
            for axis, measured_value in zip(
                space.axes, measurement.point.values, strict=True
            )
            for measured_physical in (axis.parameter.to_physical(measured_value),)
        )
        for measurement in found.values()
    )
    return (
        RegionBound(
            name="all-unmeasured",
            lower_bound_s=lower,
            candidate_count=unexplored,
            validated=True,
            description="validated Lipschitz envelope over the remaining grid",
        ),
    )
