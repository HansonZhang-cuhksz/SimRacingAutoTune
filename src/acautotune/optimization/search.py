from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Literal

from ..ac.cars import CarSpec, SetupParameter, corner_sibling, derive_stored_scale
from ..ac.setups import SetupValues
from ..diagnosis.playbook import order_key


class SearchSpaceError(ValueError):
    """Raised when a car setup cannot define a legal finite search space."""


@dataclass(frozen=True)
class SetupPoint:
    """A complete setup vector in the stored representation the game reads."""

    values: tuple[float, ...]


@dataclass(frozen=True)
class ParameterAxis:
    """One setting the search may move, and the values it may take.

    `members` names the car's own parameters the axis moves together, and is
    empty for a single parameter. Where the premise holds — the two pressures
    on one axle are one setting, as are the springs and the dampers, which is
    why the sweep already moves both corners at once — the axle is one axis,
    not two. A run then explores the front and rear settings, never a car
    with one soft front corner and one stiff: that asymmetry is ruled out by
    the premise, not a setup worth a stint of the car's time.
    """

    parameter: SetupParameter
    stored_values: tuple[float, ...]
    #: The factor reconciling the file's unit with the declared one, when the
    #: car writes a finer unit than its `setup.ini` says (`ADR-0064`). 1.0 for
    #: every parameter whose file already agrees with its declaration.
    scale: float = 1.0
    members: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.stored_values:
            raise SearchSpaceError(f"{self.parameter.key} has no legal search values")
        if len(set(self.stored_values)) != len(self.stored_values):
            raise SearchSpaceError(f"{self.parameter.key} has duplicate search values")
        if any(not self.parameter.is_legal(value) for value in self.stored_values):
            raise SearchSpaceError(
                f"{self.parameter.key} has a search value outside the car's declaration"
            )

    @property
    def key(self) -> str:
        """The name the axis is known by — a parameter key or a group name."""
        return self.parameter.key

    @property
    def stage(self) -> int:
        """The existing hard tuning-order stage for this parameter."""
        return order_key(self.parameter.key)

    @property
    def physical_values(self) -> tuple[float, ...]:
        """The physical values represented by the stored search values."""
        return tuple(self.parameter.to_physical(value) for value in self.stored_values)


@dataclass(frozen=True)
class SingleChange:
    """One legal transition between two complete setup vectors."""

    parameter: str
    before_stored: float
    after_stored: float
    before_physical: float
    after_physical: float
    stage: int


@dataclass(frozen=True)
class Transition:
    """A one-parameter step used to reach a multi-parameter candidate."""

    before: SetupPoint
    after: SetupPoint
    change: SingleChange


def _declared_grid(parameter: SetupParameter) -> tuple[float, ...]:
    """Return a finite grid derived from the parameter's own declaration.

    A positive `STEP` is required for a finite certificate. Physical values
    are kept in physical form; click-index values are kept as indices.
    """
    if parameter.stores_click_index:
        return tuple(float(index) for index in range(parameter.click_count))
    if parameter.step <= 0.0:
        raise SearchSpaceError(
            f"{parameter.key} has no positive declared step; a finite search grid "
            "must be supplied explicitly"
        )
    span = parameter.maximum - parameter.minimum
    count = int(math.floor(span / parameter.step + 1e-9))
    values = [parameter.minimum + index * parameter.step for index in range(count + 1)]
    if not values:
        values = [parameter.minimum]
    if values[-1] < parameter.maximum - 1e-9:
        values.append(parameter.maximum)
    return tuple(values)


@dataclass(frozen=True)
class SearchSpace:
    """A car-derived, finite setup domain with the project's change discipline."""

    car_id: str
    axes: tuple[ParameterAxis, ...]
    baseline_setup: SetupValues
    baseline: SetupPoint

    @classmethod
    def from_car(
        cls,
        spec: CarSpec,
        setup: SetupValues,
        values: Mapping[str, Iterable[float]] | None = None,
        keys: Iterable[str] | None = None,
    ) -> SearchSpace:
        """Build the domain from the car's declarations and a fitted setup.

        `values`, when supplied, contains stored values for selected parameters.
        This is how a caller supplies a measured finite grid for a physical
        parameter whose useful range is narrower than the declaration. Every
        supplied value is still checked against the car before it is accepted.

        `keys`, when supplied, is the search domain: the declared parameters
        the run will move. A real car declares fifty of them, and a
        certificate over all fifty is not reachable from any evening of
        stints — nor is it how a race engineer works. Naming the domain is
        the caller's decision, and the certificate records it as an
        assumption, so a claim about a subset never reads as a claim about
        the whole car. A parameter the car does not declare is refused.
        """
        overrides = {key.upper(): tuple(float(value) for value in found) for key, found in (values or {}).items()}
        unknown = sorted(set(overrides) - set(spec.parameters))
        if unknown:
            raise SearchSpaceError(
                f"the search values name parameters the car does not declare: {', '.join(unknown)}"
            )
        domain: frozenset[str] | None = None
        if keys is not None:
            wanted = {key.upper() for key in keys}
            fuel_keys = {k for k in wanted if k == "FUEL"}
            if fuel_keys:
                raise SearchSpaceError(
                    "auto tuning cannot change fuel level: fuel load is fixed by session strategy"
                )
            compound_keys = {k for k in wanted if k == "TYRES" or "COMPOUND" in k}
            if compound_keys:
                raise SearchSpaceError(
                    f"auto tuning cannot change the tyre compound ({', '.join(sorted(compound_keys))}): "
                    "compound selection belongs to the session scenario"
                )
            driver_aid_keys = {
                k
                for k in wanted
                if k in ("ABS", "TC", "TRACTION_CONTROL")
                or "TRACTION_CONTROL" in k
                or k.startswith("ABS_")
                or k.startswith("TC_")
            }
            if driver_aid_keys:
                raise SearchSpaceError(
                    f"auto tuning cannot change driver aids ({', '.join(sorted(driver_aid_keys))}): "
                    "ABS and traction control belong to driver preference and are less related to chassis dynamics"
                )
            undeclared = sorted(wanted - set(spec.parameters))
            if undeclared:
                raise SearchSpaceError(
                    f"the search domain names parameters the car does not declare: "
                    f"{', '.join(undeclared)}"
                )
            if not wanted:
                raise SearchSpaceError("the search domain is empty; name at least one parameter")
            domain = frozenset(wanted)

        def _is_disallowed(key: str) -> bool:
            k = key.upper()
            return (
                k == "FUEL"
                or k == "TYRES"
                or "COMPOUND" in k
                or k in ("ABS", "TC", "TRACTION_CONTROL")
                or "TRACTION_CONTROL" in k
                or k.startswith("ABS_")
                or k.startswith("TC_")
            )

        ordered = sorted(
            [
                parameter
                for parameter in spec.parameters.values()
                if not _is_disallowed(parameter.key)
            ],
            key=lambda parameter: (order_key(parameter.key), parameter.key),
        )
        if domain is not None:
            ordered = [parameter for parameter in ordered if parameter.key in domain]
        axes: list[ParameterAxis] = []
        baseline_values: list[float] = []
        entries: dict[str, tuple[SetupParameter, float, float]] = {}
        # A family — CAMBER_LF, CAMBER_RF and the rest — is written in one
        # unit, and the family is what settles it. One value alone is often
        # ambiguous: a range that includes zero stays inside it however far
        # the value is divided, so -13 is legal after dividing by ten, by a
        # hundred or by a thousand. Requiring one factor to reconcile every
        # value of the family gives a single answer.
        family_values: dict[str, list[float]] = {}
        for parameter in spec.parameters.values():
            stored = setup.get(parameter.key)
            if stored is None:
                continue
            family = parameter.key.rsplit("_", 1)[0]
            family_values.setdefault(family, []).append(stored)
        for parameter in ordered:
            stored = setup.get(parameter.key)
            if stored is None:
                raise SearchSpaceError(
                    f"{parameter.key} is declared by {spec.car_id} but is missing from the fitted setup"
                )
            scale = 1.0
            if not parameter.is_legal(stored):
                # A car that writes a finer unit than it declares is adopted
                # with the factor that reconciles the two, when exactly one
                # does (`ADR-0064`). The declaration is converted into the
                # file's unit, so the axis, its grid and its bounds all speak
                # the unit the file holds.
                derived = derive_stored_scale(
                    parameter, family_values.get(parameter.key.rsplit("_", 1)[0], [stored])
                )
                if derived is None:
                    raise SearchSpaceError(
                        f"{parameter.key} = {stored} is outside the {spec.car_id} "
                        "declaration, and no whole power of ten reconciles it"
                    )
                scale = derived
                # The declaration's step is in the declared unit and does not
                # divide the file's values — a camber declared in whole
                # degrees steps -50, -40, ... and never lands on -27. The
                # file's own granularity is one unit of the finer scale, which
                # is the finest change it can express, so that is the step.
                parameter = replace(
                    parameter,
                    minimum=parameter.minimum / scale,
                    maximum=parameter.maximum / scale,
                    step=1.0,
                )
            entries[parameter.key] = (parameter, stored, scale)

        # The axle premise: on the stages where a corner's setting is the
        # axle's setting — springs, dampers — the two corners move
        # as one axis, as the sweep already does. Alignment and tyre pressures
        # stay per corner: track corners are sometimes left- or right-biased,
        # so different tyre pressures on sides are often optimal, and alignment
        # already allows asymmetric setups. A group forms only when the premise
        # actually holds: both corners present, the declarations equal, and
        # the fitted values equal. A car set asymmetric — one front corner
        # softer than the other — keeps its per-corner axes and says why.
        coupled_stages = frozenset({2, 4})
        grouped: set[str] = set()
        for parameter in ordered:
            if parameter.key in grouped:
                continue
            processed, stored, scale = entries[parameter.key]
            sibling = corner_sibling(parameter.key)
            members: tuple[str, ...] = ()
            grid_source = processed
            if (
                order_key(parameter.key) in coupled_stages
                and sibling is not None
                and sibling in entries
                and sibling not in grouped
            ):
                sibling_parameter, sibling_stored, sibling_scale = entries[sibling]
                declaration = (
                    processed.minimum,
                    processed.maximum,
                    processed.step,
                    processed.show_clicks,
                )
                sibling_declaration = (
                    sibling_parameter.minimum,
                    sibling_parameter.maximum,
                    sibling_parameter.step,
                    sibling_parameter.show_clicks,
                )
                if declaration == sibling_declaration and (stored, scale) == (
                    sibling_stored,
                    sibling_scale,
                ):
                    token = parameter.key.rsplit("_", 1)[-1]
                    axle = "FRONT" if token in ("LF", "RF") else "REAR"
                    group_key = f"{parameter.key.rsplit('_', 1)[0]}_{axle}"
                    parameter = replace(processed, key=group_key, name=group_key)
                    members = (grid_source.key, sibling)
                    grouped.add(sibling)
            else:
                parameter = processed
            chosen = (
                overrides[grid_source.key]
                if grid_source.key in overrides
                else _declared_grid(grid_source)
            )
            if not chosen:
                raise SearchSpaceError(f"{grid_source.key} has no search values")
            if entries[grid_source.key][1] not in chosen:
                raise SearchSpaceError(
                    f"the fitted {grid_source.key} value {entries[grid_source.key][1]} "
                    "is not in this search grid"
                )
            axes.append(
                ParameterAxis(parameter, tuple(sorted(set(chosen))), entries[grid_source.key][2], members)
            )
            baseline_values.append(entries[grid_source.key][1])

        return cls(
            car_id=spec.car_id,
            axes=tuple(axes),
            baseline_setup=setup,
            baseline=SetupPoint(tuple(baseline_values)),
        )

    @property
    def keys(self) -> tuple[str, ...]:
        """The parameter keys in the hard tuning order."""
        return tuple(axis.key for axis in self.axes)

    @property
    def stages(self) -> tuple[int, ...]:
        """The ordered stages represented in this car's domain."""
        return tuple(sorted({axis.stage for axis in self.axes}))

    @property
    def candidate_count(self) -> int:
        """The number of legal grid points, without materialising them."""
        return math.prod(len(axis.stored_values) for axis in self.axes)

    def axis(self, key: str) -> ParameterAxis:
        """Return one axis by the car-declared key."""
        wanted = key.upper()
        for axis in self.axes:
            if axis.key == wanted:
                return axis
        raise SearchSpaceError(f"{self.car_id} does not have a search axis named {key}")

    def point(self, values: Mapping[str, float]) -> SetupPoint:
        """Create and validate a complete stored setup point."""
        found = {key.upper(): float(value) for key, value in values.items()}
        missing = [key for key in self.keys if key not in found]
        if missing:
            raise SearchSpaceError(f"a setup point is missing {', '.join(missing)}")
        point = SetupPoint(tuple(found[key] for key in self.keys))
        self.validate(point)
        return point

    def validate(self, point: SetupPoint) -> None:
        """Refuse a point that is not a member of the declared grid."""
        if len(point.values) != len(self.axes):
            raise SearchSpaceError("a setup point does not have one value per car parameter")
        for axis, value in zip(self.axes, point.values, strict=True):
            if value not in axis.stored_values:
                raise SearchSpaceError(
                    f"{axis.key} = {value} is not one of the search values declared for this run"
                )

    def setup_for(self, point: SetupPoint) -> SetupValues:
        """Apply a point to the fitted setup without losing its file metadata."""
        self.validate(point)
        changes = {}
        for axis, value, baseline in zip(
            self.axes, point.values, self.baseline.values, strict=True
        ):
            if value != baseline:
                # A grouped axis moves every member together; a single one
                # moves itself.
                for key in axis.members or (axis.key,):
                    changes[key] = value
        return self.baseline_setup.with_values(changes)

    def changes(self, before: SetupPoint, after: SetupPoint) -> tuple[SingleChange, ...]:
        """Describe every parameter change between before and after."""
        self.validate(before)
        self.validate(after)
        return tuple(
            SingleChange(
                parameter=axis.key,
                before_stored=old,
                after_stored=new,
                before_physical=axis.parameter.to_physical(old),
                after_physical=axis.parameter.to_physical(new),
                stage=axis.stage,
            )
            for axis, old, new in zip(
                self.axes, before.values, after.values, strict=True
            )
            if old != new
        )

    def single_change(self, before: SetupPoint, after: SetupPoint) -> SingleChange:
        """Describe one transition and reject multi-parameter moves."""
        diffs = self.changes(before, after)
        if len(diffs) != 1:
            raise SearchSpaceError(
                "one experiment must change exactly one declared parameter"
            )
        return diffs[0]

    def transitions_to(self, target: SetupPoint) -> tuple[Transition, ...]:
        """Build an ordered, one-parameter path from the fitted setup."""
        return self.transitions_from(self.baseline, target)

    def transitions_from(
        self, start: SetupPoint, target: SetupPoint
    ) -> tuple[Transition, ...]:
        """Build an ordered, one-parameter path from `start` to `target`.

        The axes are walked in the hard tuning order, so a multi-parameter
        move is still reached one legal change at a time from wherever the
        car actually is — which is what lets the search go measure a far
        corner of the grid without breaking the discipline.
        """
        self.validate(start)
        self.validate(target)
        current = start
        transitions: list[Transition] = []
        for index, _axis in enumerate(self.axes):
            if current.values[index] == target.values[index]:
                continue
            values = list(current.values)
            values[index] = target.values[index]
            after = SetupPoint(tuple(values))
            transitions.append(Transition(current, after, self.single_change(current, after)))
            current = after
        return tuple(transitions)

    def neighbors(self, point: SetupPoint, stage: int) -> tuple[SetupPoint, ...]:
        """Return one-parameter candidates from one hard-order stage."""
        self.validate(point)
        candidates: list[SetupPoint] = []
        for index, axis in enumerate(self.axes):
            if axis.stage != stage:
                continue
            for value in axis.stored_values:
                if value == point.values[index]:
                    continue
                values = list(point.values)
                values[index] = value
                candidates.append(SetupPoint(tuple(values)))
        return tuple(candidates)


@dataclass(frozen=True)
class Measurement:
    """A setup's measured lap-time mean and its confidence radius."""

    point: SetupPoint
    mean_lap_s: float
    radius_s: float
    laps: int
    confidence: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.mean_lap_s) or not math.isfinite(self.radius_s):
            raise SearchSpaceError("a measurement must have finite lap-time values")
        if self.radius_s < 0.0:
            raise SearchSpaceError("a confidence radius cannot be negative")
        if self.laps < 1:
            raise SearchSpaceError("a measurement must contain at least one counted lap")
        if not 0.0 < self.confidence < 1.0:
            raise SearchSpaceError("measurement confidence must be between zero and one")

    @property
    def lower_s(self) -> float:
        """The optimistic, fastest lap time still supported by this measurement."""
        return self.mean_lap_s - self.radius_s

    @property
    def upper_s(self) -> float:
        """The conservative, slowest lap time still supported by this measurement."""
        return self.mean_lap_s + self.radius_s


@dataclass(frozen=True)
class RegionBound:
    """A conservative lower bound for an untested region of the grid."""

    name: str
    lower_bound_s: float
    candidate_count: int
    validated: bool
    description: str = ""

    def __post_init__(self) -> None:
        if not self.name:
            raise SearchSpaceError("a bounded region needs a name")
        if not math.isfinite(self.lower_bound_s):
            raise SearchSpaceError("a region bound must be finite")
        if self.candidate_count < 1:
            raise SearchSpaceError("a bounded region must contain a candidate")


CertificateStatus = Literal["best_measured", "certified_epsilon_optimal"]


@dataclass(frozen=True)
class OptimizationCertificate:
    """What the search can defend about its incumbent setup."""

    status: CertificateStatus
    incumbent: SetupPoint
    incumbent_mean_s: float
    incumbent_upper_s: float
    epsilon_s: float
    confidence: float
    remaining_lower_bound_s: float | None
    unexplored_count: int
    reason: str
    assumptions: tuple[str, ...]

    @property
    def certified(self) -> bool:
        """Whether the certificate supports an epsilon-optimality claim."""
        return self.status == "certified_epsilon_optimal"


def certify(
    space: SearchSpace,
    measurements: Iterable[Measurement],
    regions: Iterable[RegionBound],
    *,
    epsilon_s: float,
    confidence: float,
    assumptions: Iterable[str] = (),
) -> OptimizationCertificate:
    """Return a confidence certificate without overclaiming the search.

    `RegionBound.lower_bound_s` is an optimistic lap-time bound: every setup
    in that region is at least this slow under the stated model. The bound is
    the part a physics-informed surrogate or branch-and-bound implementation
    must validate. Without it, the result is explicitly best-measured only.
    """
    if epsilon_s < 0.0 or not math.isfinite(epsilon_s):
        raise SearchSpaceError("epsilon must be finite and non-negative")
    if not 0.0 < confidence < 1.0:
        raise SearchSpaceError("certificate confidence must be between zero and one")

    found = tuple(measurements)
    if not found:
        raise SearchSpaceError("a certificate needs at least one measured setup")
    for measurement in found:
        space.validate(measurement.point)
        if measurement.confidence < confidence:
            raise SearchSpaceError(
                "every measurement must meet the certificate's requested confidence"
            )
    if len({measurement.point for measurement in found}) != len(found):
        raise SearchSpaceError("a setup may be measured only once in a certificate")

    measured_points = {measurement.point for measurement in found}
    incumbent = min(found, key=lambda measurement: measurement.mean_lap_s)
    bounded = tuple(regions)
    unexplored_count = sum(region.candidate_count for region in bounded)
    expected_unexplored = space.candidate_count - len(measured_points)
    remaining = min(
        (
            [
                measurement.lower_s
                for measurement in found
                if measurement.point != incumbent.point
            ]
            + [region.lower_bound_s for region in bounded]
        ),
        default=None,
    )
    all_bounds_valid = bool(bounded) and all(region.validated for region in bounded)
    domain_fully_measured = len(measured_points) == space.candidate_count
    coverage_complete = unexplored_count == expected_unexplored
    complete = domain_fully_measured or (
        expected_unexplored > 0 and coverage_complete and all_bounds_valid
    )
    safe_gap = remaining is None or remaining >= incumbent.upper_s - epsilon_s
    certified = complete and safe_gap
    status: CertificateStatus = (
        "certified_epsilon_optimal" if certified else "best_measured"
    )
    if certified:
        reason = (
            f"no measured competitor or bounded untested region can be faster than the "
            f"incumbent by more than {epsilon_s:.3f} s at confidence {confidence:.3f}"
        )
    elif not bounded and not domain_fully_measured:
        reason = (
            "the search has a best measured setup, but no validated lower bound covers "
            "every untested region"
        )
    elif not coverage_complete and not domain_fully_measured:
        reason = "the supplied bounds do not cover every untested setup"
    elif not all_bounds_valid and not domain_fully_measured:
        reason = (
            "the search has a best measured setup, but no validated lower bound covers "
            "every untested region"
        )
    elif not safe_gap:
        reason = (
            "an untested setup or measured competitor could still be faster than the "
            "incumbent by more than the requested tolerance"
        )
    else:
        reason = "the search has not measured every legal setup or supplied a complete bound"
    return OptimizationCertificate(
        status=status,
        incumbent=incumbent.point,
        incumbent_mean_s=incumbent.mean_lap_s,
        incumbent_upper_s=incumbent.upper_s,
        epsilon_s=epsilon_s,
        confidence=confidence,
        remaining_lower_bound_s=remaining,
        unexplored_count=unexplored_count,
        reason=reason,
        assumptions=tuple(assumptions),
    )
