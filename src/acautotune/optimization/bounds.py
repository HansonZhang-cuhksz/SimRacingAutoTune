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


def tightest_region_bounds(
    space: SearchSpace,
    measurements: tuple[Measurement, ...],
    sensitivities_s_per_unit: Mapping[str, float],
    *,
    noise_radius_s: float = 0.0,
    max_regions: int = 4096,
) -> tuple[RegionBound, ...]:
    """The candidate partition whose weakest region promises the most.

    Three partitions are sound for any evidence — split at the measured
    values, and fixed cells two and three deep — and which one refines
    depends on the shape the search left behind. Rather than hardcode a
    choice the evidence should make, each is computed and the one with the
    highest weakest-region lower bound is returned: a certificate's epsilon
    is set by its weakest region, so that is the number to compare, and
    every candidate is sound, so the winner is sound too.

    Measured on the study law (`scripts/check_certificate_tightness.py`):
    the run partition collapses to a single box as soon as coverage touches
    every axis value, while fixed cells keep refining, and the certified
    epsilon falls from 3.2 s to 0.93 s at 160 of 256 setups measured.
    """
    candidates: list[tuple[RegionBound, ...]] = []
    runs = regionwise_lipschitz_bounds(
        space,
        measurements,
        sensitivities_s_per_unit,
        noise_radius_s=noise_radius_s,
        max_regions=max_regions,
    )
    if runs:
        candidates.append(runs)
    for cells in (2, 3):
        found = regionwise_lipschitz_bounds(
            space,
            measurements,
            sensitivities_s_per_unit,
            noise_radius_s=noise_radius_s,
            max_regions=max_regions,
            cells=cells,
        )
        if found:
            candidates.append(found)
    if not candidates:
        return ()
    return max(candidates, key=lambda regions: min(r.lower_bound_s for r in regions))


def regionwise_lipschitz_bounds(
    space: SearchSpace,
    measurements: tuple[Measurement, ...],
    sensitivities_s_per_unit: Mapping[str, float],
    *,
    noise_radius_s: float = 0.0,
    max_regions: int = 4096,
    cells: int | None = None,
) -> tuple[RegionBound, ...]:
    """Bound every unmeasured box of the grid with its own anchored constant.

    The single-region envelope (`lipschitz_region_bounds`) must price the
    steepest region of the law everywhere, so it is loose far from the
    measurements. This provider instead bounds each box of a partition of
    the grid on its own: every anchor offers
    ``mean - radius - noise - weighted reach to the box's corners``, the
    strongest offer wins, and the reach is exact because the maximum
    weighted distance from a point to a box is attained at a corner. The
    boxes partition the whole grid, so the counts cover every unmeasured
    setup exactly and `certify` can check completeness.

    Two partitions are available, and which one refines depends on the
    evidence. The default splits each axis at the measured values, which
    refines only where an axis value was never measured — the shape a
    sparse, clustered search leaves behind. `cells` instead splits every
    axis into a fixed number of contiguous groups whatever was measured,
    which is the shape coverage-spreading leaves behind: it measures every
    axis value early, the run partition then collapses to one box, and only
    a fixed cell grid still has small boxes to price.

    The number of boxes is the product of the per-axis group counts. When
    it passes `max_regions` the provider falls back to the single
    conservative region, which is always sound and never tight; the caller
    learns which happened from the region names.
    """
    if noise_radius_s < 0.0 or not math.isfinite(noise_radius_s):
        raise SearchSpaceError("the noise radius must be finite and non-negative")
    if max_regions < 1:
        raise SearchSpaceError("at least one region must be allowed")
    if cells is not None and cells < 1:
        raise SearchSpaceError("a cell partition needs at least one cell per axis")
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

    if cells is None:
        # Per axis, split the stored grid into maximal runs of measured
        # values and runs of unmeasured ones; runs alternate by construction.
        runs_per_axis: list[list[tuple[tuple[float, ...], bool]]] = []
        for index, axis in enumerate(space.axes):
            measured_values = {point.values[index] for point in found}
            runs: list[tuple[tuple[float, ...], bool]] = []
            current: list[float] = []
            current_flag: bool | None = None
            for stored in axis.stored_values:
                flag = stored in measured_values
                if current_flag is None or flag == current_flag:
                    current.append(stored)
                else:
                    runs.append((tuple(current), current_flag))
                    current = [stored]
                current_flag = flag
            runs.append((tuple(current), current_flag if current_flag is not None else False))
            runs_per_axis.append(runs)
    else:
        runs_per_axis = []
        for axis in space.axes:
            values = axis.stored_values
            groups = min(cells, len(values))
            runs_per_axis.append(
                [
                    (
                        tuple(
                            values[
                                index * len(values) // groups : (index + 1) * len(values) // groups
                            ]
                        ),
                        False,
                    )
                    for index in range(groups)
                ]
            )
        # Every value must land in exactly one group; the integer split above
        # covers all of them because groups <= len(values).
        runs_per_axis = [
            [(run[0], run[1]) for run in runs if run[0]] for runs in runs_per_axis
        ]

    box_count = math.prod(len(runs) for runs in runs_per_axis)
    if box_count > max_regions:
        return lipschitz_region_bounds(
            space,
            measurements,
            sensitivities,
            noise_radius_s=noise_radius_s,
        )

    physical_of = {
        axis.key: {stored: axis.parameter.to_physical(stored) for stored in axis.stored_values}
        for axis in space.axes
    }

    regions: list[RegionBound] = []

    def bound_box(chosen: list[tuple[tuple[float, ...], bool]]) -> None:
        grid_points = math.prod(len(run[0]) for run in chosen)
        inside = [
            point
            for point in found
            if all(point.values[index] in chosen[index][0] for index in range(len(space.axes)))
        ]
        candidate_count = grid_points - len(inside)
        if candidate_count < 1:
            return
        lower = max(
            measurement.mean_lap_s
            - measurement.radius_s
            - noise_radius_s
            - sum(
                sensitivities[axis.key]
                * max(
                    abs(
                        physical_of[axis.key][measurement.point.values[index]]
                        - physical_of[axis.key][run[0][0]]
                    ),
                    abs(
                        physical_of[axis.key][measurement.point.values[index]]
                        - physical_of[axis.key][run[0][-1]]
                    ),
                )
                for index, (axis, run) in enumerate(zip(space.axes, chosen, strict=True))
            )
            for measurement in found.values()
        )
        regions.append(
            RegionBound(
                name=f"box-{len(regions)}",
                lower_bound_s=lower,
                candidate_count=candidate_count,
                validated=True,
                description="region-wise Lipschitz bound over one box of the grid",
            )
        )

    def walk(axis_index: int, chosen: list[tuple[tuple[float, ...], bool]]) -> None:
        if axis_index == len(runs_per_axis):
            bound_box(chosen)
            return
        for run in runs_per_axis[axis_index]:
            walk(axis_index + 1, [*chosen, run])

    walk(0, [])
    if not regions:
        return ()
    return tuple(regions)
