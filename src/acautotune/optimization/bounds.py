from __future__ import annotations

import math
from collections.abc import Mapping

from .search import Measurement, RegionBound, SearchSpace, SearchSpaceError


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
    try:
        sensitivities = {
            key.upper(): float(value) for key, value in sensitivities_s_per_unit.items()
        }
    except (AttributeError, TypeError, ValueError) as error:
        raise SearchSpaceError(
            "Lipschitz sensitivities must use string parameter names and numeric values"
        ) from error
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
    lower = min(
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
