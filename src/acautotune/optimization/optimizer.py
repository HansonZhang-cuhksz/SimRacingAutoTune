from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .search import (
    Measurement,
    OptimizationCertificate,
    RegionBound,
    SearchSpace,
    SearchSpaceError,
    SetupPoint,
    certify,
)
from .telemetry import UnmeasurableSession


class OptimizationUserStop(Exception):
    """Raised when the user requests an early stop of the optimization search."""


@dataclass(frozen=True)
class Prediction:
    """A model prediction used to choose the next expensive evaluation."""

    mean_lap_s: float
    radius_s: float

    def __post_init__(self) -> None:
        if not math.isfinite(self.mean_lap_s) or not math.isfinite(self.radius_s):
            raise SearchSpaceError("a prediction must have finite lap-time values")
        if self.radius_s < 0.0:
            raise SearchSpaceError("a prediction radius cannot be negative")

    @property
    def lower_s(self) -> float:
        """The optimistic lap time used for exploration."""
        return self.mean_lap_s - self.radius_s


@dataclass(frozen=True)
class Proposal:
    """One model-ranked setup proposal and the stage it belongs to."""

    point: SetupPoint
    stage: int
    prediction: Prediction


@dataclass(frozen=True)
class OptimizationRun:
    """The measured evidence and certificate produced by one search run."""

    measurements: tuple[Measurement, ...]
    proposals: tuple[Proposal, ...]
    restorations: tuple[SetupPoint, ...]
    incumbent: Measurement
    certificate: OptimizationCertificate
    #: Stints the car ran without producing a measurement, and why. They are
    #: kept because a run that silently drove three laps and moved on is not
    #: the same as a run that drove nothing.
    skipped: tuple[str, ...] = ()
    #: The setup to hand the driver. It is the one the car's behaviour
    #: preferred when a judge was supplied, because a quicker lap with worse
    #: behaviour is the driver or the conditions rather than the setup; with
    #: no judge it is the quickest measured setup, and ``incumbent`` is the
    #: same thing.
    chosen: Measurement | None = None

    @property
    def evaluated_count(self) -> int:
        """How many distinct setup vectors were measured."""
        return len(self.measurements)

    @property
    def physical_evaluation_count(self) -> int:
        """How many stints the evaluator ran, including restores."""
        return len(self.measurements) + len(self.restorations)


Predictor = Callable[[SetupPoint], Prediction]
Evaluator = Callable[[SetupPoint], Measurement]
RegionProvider = Callable[[tuple[Measurement, ...]], Iterable[RegionBound]]


def _farthest_unmeasured(
    space: SearchSpace, measured: set[SetupPoint]
) -> SetupPoint | None:
    """An unmeasured setup as far as possible from everything measured.

    The true farthest point would need the whole grid materialised, which
    the search never does — a real car's grid is far too large. The
    separable score used here is a lower bound on the distance to the
    nearest measured setup (each axis contributes at least its own
    distance to the nearest measured value on that axis), and it is
    maximised, per axis, at one of the axis's endpoints. The result is a
    coverage choice, not a prediction: it says where the evidence is
    thinnest, and the path discipline does the reaching.
    """
    if len(measured) >= space.candidate_count:
        return None

    def distance_on(axis_index: int, stored: float) -> float:
        axis = space.axes[axis_index]
        physical = axis.parameter.to_physical(stored)
        measured_values = {point.values[axis_index] for point in measured}
        return min(
            abs(physical - axis.parameter.to_physical(value)) for value in measured_values
        )

    # Rank each axis's stored values by distance to the nearest measured
    # value on that axis. The extreme corners win per axis, but when even
    # the corners are measured the remaining gaps are combinations of
    # measured values — invisible to any per-axis score — so the fallback
    # below walks combinations of the top-ranked values, bounded so the
    # grid itself is never materialised.
    ranked = [
        sorted(axis.stored_values, key=lambda stored: -distance_on(index, stored))[:4]
        for index, axis in enumerate(space.axes)
    ]
    if math.prod(len(candidates) for candidates in ranked) > 4096:
        ranked = [candidates[:1] for candidates in ranked]

    from itertools import product

    for combo in product(*ranked):
        point = SetupPoint(tuple(combo))
        if point not in measured:
            return point
    return None


def _observe_prediction_model(predictor: Predictor, measurement: Measurement) -> None:
    """Give an adaptive predictor the evidence it has just measured."""
    observe = getattr(predictor, "observe", None)
    if observe is not None:
        observe(measurement)


class StructuredOptimizer:
    """Search staged one-parameter neighbors with a model-guided budget.

    The predictor is a proposal model, not evidence. It ranks the next legal
    neighbor by an optimistic lower confidence bound. The evaluator remains
    the authority: it can be the Assetto Corsa rig, a validated time model, or
    a test evaluator. A run without validated bounds is deliberately reported
    as `best_measured` by `certify`.
    """

    def __init__(
        self,
        space: SearchSpace,
        predictor: Predictor,
        evaluator: Evaluator,
        *,
        max_evaluations: int,
        max_non_improving_per_stage: int = 2,
        max_passes: int = 1,
        epsilon_s: float | None = 0.0,
        confidence: float = 0.95,
        assumptions: Iterable[str] = (),
        explore_unmeasured: bool = False,
        on_measured=None,
        judge=None,
        should_stop: Callable[[], bool] | None = None,
    ) -> None:
        if max_evaluations < 1:
            raise SearchSpaceError("the search budget must include the baseline")
        if max_passes < 1:
            raise SearchSpaceError("the search needs at least one pass over the tuning stages")
        if max_non_improving_per_stage < 1:
            raise SearchSpaceError("each stage needs at least one non-improvement allowance")
        if epsilon_s is not None and (epsilon_s < 0.0 or not math.isfinite(epsilon_s)):
            raise SearchSpaceError("epsilon must be finite and non-negative")
        if not 0.0 < confidence < 1.0:
            raise SearchSpaceError("confidence must be between zero and one")
        self.space = space
        self.predictor = predictor
        self.evaluator = evaluator
        self.max_evaluations = max_evaluations
        self.max_non_improving_per_stage = max_non_improving_per_stage
        self.max_passes = max_passes
        self.epsilon_s = epsilon_s
        self.confidence = confidence
        self.assumptions = tuple(assumptions)
        self.explore_unmeasured = explore_unmeasured
        self.on_measured = on_measured
        #: Decides whether a change made the car better by what the car did,
        #: not by the stopwatch. It returns "better", "worse" or "unclear";
        #: unclear falls back to the lap time, and None means lap time only.
        self.judge = judge
        self.should_stop = should_stop

    def _next_proposal(
        self,
        current: SetupPoint,
        stage: int,
        seen: set[SetupPoint],
    ) -> Proposal | None:
        """Rank unseen neighbors by the predictor's optimistic bound."""
        candidates = [point for point in self.space.neighbors(current, stage) if point not in seen]
        if not candidates:
            return None
        ranked = []
        for point in candidates:
            prediction = self.predictor(point)
            ranked.append(
                Proposal(point=point, stage=stage, prediction=prediction)
            )
        ranked.sort(key=lambda proposal: (proposal.prediction.lower_s, proposal.point.values))
        return ranked[0]

    def run(
        self,
        regions: Iterable[RegionBound] | RegionProvider = (),
    ) -> OptimizationRun:
        """Run the staged search and make the strongest supported claim."""
        skipped: list[str] = []

        def evaluate(point: SetupPoint) -> Measurement | None:
            """Evaluate a point, and keep the physical setup state explicit.

            A stint that produced too few laps to be evidence is not a fault
            in the run: the setup change was applied and the car drove. It is
            recorded as skipped and the search goes on, because a measurement
            the car failed to produce must not throw away the measurements it
            did produce — measured on this machine, one such stint aborted a
            run that had already measured five.
            """
            if callable(self.should_stop) and self.should_stop():
                raise OptimizationUserStop("optimization stopped by user")
            try:
                measured = self.evaluator(point)
            except UnmeasurableSession as error:
                skipped.append(f"{point.values}: {error}")
                return None
            if measured.point != point:
                raise SearchSpaceError(
                    "the evaluator returned a measurement for a different setup"
                )
            self.space.validate(measured.point)
            return measured

        baseline = evaluate(self.space.baseline)
        if baseline is None:
            raise SearchSpaceError(
                f"the baseline could not be measured, so there is nothing to compare "
                f"against: {skipped[-1]}"
            )
        self.space.validate(baseline.point)
        _observe_prediction_model(self.predictor, baseline)
        if self.on_measured is not None:
            self.on_measured(baseline)

        measurements_by_point = {baseline.point: baseline}
        proposals: list[Proposal] = []
        restorations: list[SetupPoint] = []
        seen = {baseline.point}
        current = baseline.point
        current_measurement = baseline
        physical_point = baseline.point

        def restore(point: SetupPoint) -> None:
            """Put the car back at the incumbent through legal single changes.

            The path is walked one parameter at a time in the hard tuning
            order, so a restore after an exploration path was cut short by
            the budget still moves the car in the discipline it is meant to
            keep.
            """
            nonlocal physical_point
            if physical_point == point:
                return
            for transition in self.space.transitions_from(physical_point, point):
                if callable(self.should_stop) and self.should_stop():
                    break
                evaluate(transition.after)
                physical_point = transition.after
            restorations.append(point)

        try:
            for pass_index in range(1, self.max_passes + 1):
                if callable(self.should_stop) and self.should_stop():
                    break
                improved_in_pass = False
                if pass_index == 1:
                    stages_to_run = self.space.stages
                else:
                    stages_to_run = (
                        tuple(s for s in (1, 3) if s in self.space.stages)
                        or self.space.stages
                    )

                for stage in stages_to_run:
                    if callable(self.should_stop) and self.should_stop():
                        break
                    stalled = 0
                    while len(measurements_by_point) < self.max_evaluations:
                        if callable(self.should_stop) and self.should_stop():
                            raise OptimizationUserStop("optimization stopped by user")
                        restore(current)
                        proposal = self._next_proposal(current, stage, seen)
                        if proposal is None:
                            break
                        proposals.append(proposal)
                        measured = evaluate(proposal.point)
                        physical_point = proposal.point
                        if measured is None:
                            # The stint was driven and cannot be measured. The change
                            # is in the car, so the next proposal is ranked from where
                            # it now is, and the attempt counts as one that taught the
                            # search nothing.
                            seen.add(proposal.point)
                            stalled += 1
                            if stalled >= self.max_non_improving_per_stage:
                                break
                            continue
                        seen.add(measured.point)
                        measurements_by_point[measured.point] = measured
                        _observe_prediction_model(self.predictor, measured)
                        if self.on_measured is not None:
                            self.on_measured(measured)

                        verdict = (
                            self.judge(current, measured.point)
                            if self.judge is not None
                            else "unclear"
                        )
                        if verdict == "worse":
                            # The car did what the rule said it would not. That is a
                            # falsified hypothesis, and it is refused whatever the
                            # stopwatch says: a lap time that improved while the
                            # behaviour went the wrong way is a lap the driver or the
                            # conditions produced, not the setup.
                            stalled += 1
                            if stalled >= self.max_non_improving_per_stage:
                                break
                            continue
                        improved = (
                            verdict == "better"
                            if verdict != "unclear"
                            else measured.mean_lap_s < current_measurement.mean_lap_s
                        )
                        if improved:
                            current = measured.point
                            current_measurement = measured
                            stalled = 0
                            improved_in_pass = True
                        else:
                            stalled += 1
                            if stalled >= self.max_non_improving_per_stage:
                                break

                    restore(current)
                    if len(measurements_by_point) >= self.max_evaluations:
                        break

                if len(measurements_by_point) >= self.max_evaluations or not improved_in_pass:
                    break
        except OptimizationUserStop:
            pass

        measurements = list(measurements_by_point.values())
        if self.explore_unmeasured and not (callable(self.should_stop) and self.should_stop()):
            try:
                # The staged loop stops when improvements dry up, and a budget
                # raised past that point used to go unspent (the tightness study
                # measured exactly this). What the certificate needs priced is
                # the far, unmeasured grid, so the leftover budget goes there:
                # the farthest unmeasured setup from everything already measured
                # is reached through the ordered one-change path, measured, and
                # the next farthest point is picked from the enlarged set.
                while len(measurements_by_point) < self.max_evaluations:
                    if callable(self.should_stop) and self.should_stop():
                        break
                    target = _farthest_unmeasured(self.space, set(measurements_by_point))
                    if target is None:
                        break
                    for transition in self.space.transitions_from(physical_point, target):
                        if callable(self.should_stop) and self.should_stop():
                            break
                        if len(measurements_by_point) >= self.max_evaluations:
                            break
                        measured = evaluate(transition.after)
                        physical_point = transition.after
                        if measured is None:
                            # Driven, not measurable. The car is on this setup, so
                            # the path continues from it.
                            continue
                        if measured.point in measurements_by_point:
                            restorations.append(measured.point)
                        else:
                            measurements_by_point[measured.point] = measured
                            _observe_prediction_model(self.predictor, measured)
                            if self.on_measured is not None:
                                self.on_measured(measured)
                restore(current)
            except OptimizationUserStop:
                pass

        measurements = list(measurements_by_point.values())
        incumbent = min(measurements, key=lambda measurement: measurement.mean_lap_s)
        evidence = tuple(measurements)
        supplied_regions = regions(evidence) if callable(regions) else regions
        bounded = tuple(supplied_regions)
        if self.epsilon_s is None:
            # The certificate should say the tightest thing the evidence
            # supports, not refuse because the caller did not guess a
            # tolerance. The gap between the incumbent's slowest plausible
            # lap and the best claim anything unmeasured still allows is
            # exactly the smallest epsilon that claim can carry.
            pool = [
                measurement.lower_s
                for measurement in evidence
                if measurement.point != incumbent.point
            ] + [region.lower_bound_s for region in bounded]
            epsilon = max(0.0, incumbent.upper_s - min(pool)) if pool else 0.0
        else:
            epsilon = self.epsilon_s
        certificate = certify(
            self.space,
            evidence,
            bounded,
            epsilon_s=epsilon,
            confidence=self.confidence,
            assumptions=self.assumptions,
        )
        return OptimizationRun(
            measurements=tuple(measurements),
            proposals=tuple(proposals),
            restorations=tuple(restorations),
            incumbent=incumbent,
            certificate=certificate,
            skipped=tuple(skipped),
            # What the driver is handed: the setup the car's behaviour
            # preferred, which is the incumbent when nothing judged the
            # changes by behaviour.
            chosen=current_measurement,
        )
