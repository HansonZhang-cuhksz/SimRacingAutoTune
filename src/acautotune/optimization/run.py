from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from ..ac.setups import write_setup
from .optimizer import OptimizationRun, Prediction, RegionProvider, StructuredOptimizer
from .search import Measurement, RegionBound, SearchSpace, SetupPoint
from .session import ApplySetup, DriveSession, SessionEvaluator

Predictor = Callable[[SetupPoint], Prediction]


@dataclass(frozen=True)
class OptimizationArtifact:
    setup_path: Path
    evidence_path: Path
    run: OptimizationRun


def optimize(
    space: SearchSpace,
    *,
    apply_setup: ApplySetup,
    drive_session: DriveSession,
    predictor: Predictor,
    setup_path: Path,
    evidence_path: Path,
    max_evaluations: int,
    max_non_improving_per_stage: int = 2,
    max_passes: int = 2,
    epsilon_s: float | None = 0.0,
    confidence: float = 0.95,
    regions: Iterable[RegionBound] | RegionProvider = (),
    assumptions: Iterable[str] = (),
    metadata: dict[str, object] | None = None,
    explore_unmeasured: bool | None = None,
    judge=None,
    on_step: Callable[[int, Measurement, Measurement], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> OptimizationArtifact:
    # Coverage buys two different things, and only one of them needs bounds.
    # With a bound provider it tightens this run's certificate; without one
    # it still gathers the evidence an envelope is built from next time.
    # Leaving it on only when a bound is present deadlocks the bootstrap:
    # the first run stops at its stall point, the evidence stays too sparse
    # to validate an envelope, and no run ever earns a certificate. So the
    # caller may ask for coverage explicitly, and the CLI does exactly that
    # when the driver asked for a certificate.
    if explore_unmeasured is None:
        explore_unmeasured = bool(regions)
    evaluator = SessionEvaluator(space, apply_setup, drive_session, confidence=confidence)
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    seen: list[Measurement] = []

    def remember(measurement: Measurement) -> None:
        """Write what has been measured before the next stint, not only after.

        Measured on this machine: a run measured five stints and then stopped
        on a sixth it could not measure, and because the evidence was written
        once at the end, all of that driving left nothing behind. A run in
        progress is evidence in progress.
        """
        seen.append(measurement)
        best = min(seen, key=lambda m: m.mean_lap_s)
        write_setup(setup_path, space.setup_for(best.point))
        _write_evidence(evidence_path, seen, space, setup_path, metadata or {}, partial=True)
        step_callback = on_step or (metadata.get("on_step") if metadata and callable(metadata.get("on_step")) else None)
        if callable(step_callback):
            step_callback(len(seen), best, measurement)

    optimizer = StructuredOptimizer(
        space,
        predictor,
        evaluator,
        max_evaluations=max_evaluations,
        max_non_improving_per_stage=max_non_improving_per_stage,
        max_passes=max_passes,
        epsilon_s=epsilon_s,
        confidence=confidence,
        assumptions=assumptions,
        # Leftover budget only has somewhere useful to go when the run wants
        # coverage: for a bound provider, to tighten the certificate; for a
        # bootstrap run, to gather what an envelope will be built from.
        explore_unmeasured=explore_unmeasured,
        on_measured=remember,
        judge=judge,
        should_stop=should_stop,
    )
    try:
        run = optimizer.run(regions)
    except Exception:
        # A run that stops part way must still leave the best setup it
        # measured, both as a file and as the evidence to explain it. Leaving
        # the car wherever the last stint happened to be is how a saved setup
        # ended up at one corner's maximum pressure after an aborted run.
        chosen_point = (
            min(seen, key=lambda measurement: measurement.mean_lap_s).point
            if seen
            else space.baseline
        )
        write_setup(setup_path, space.setup_for(chosen_point))
        _write_evidence(
            evidence_path, seen, space, setup_path, metadata or {}, partial=True
        )
        raise
    # The setup the driver is given is the one the car's behaviour preferred
    # when a judge was supplied, and the quickest measured setup otherwise.
    # The certificate is a statement about lap time and stays on the lap-time
    # incumbent, so the two never argue: one says what to drive, the other
    # says what the evidence supports.
    handed = run.chosen or run.incumbent
    write_setup(setup_path, space.setup_for(handed.point))
    evidence_path.write_text(
        json.dumps(_evidence(run, space, setup_path, metadata or {}), indent=2) + "\n",
        encoding="utf-8",
    )
    return OptimizationArtifact(setup_path, evidence_path, run)


def _clean_metadata(metadata: dict[str, object]) -> dict[str, object]:
    return {k: v for k, v in metadata.items() if not callable(v)}


def _write_evidence(
    path: Path,
    measurements: list[Measurement],
    space: SearchSpace,
    setup_path: Path,
    metadata: dict[str, object],
    *,
    partial: bool,
) -> None:
    """Write the evidence gathered so far, marked while a run is still going."""
    document = {
        **_clean_metadata(metadata),
        "car_id": space.car_id,
        "setup_path": str(setup_path),
        "measurements": [_measurement(measurement) for measurement in measurements],
        "partial": partial,
    }
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def _evidence(
    run: OptimizationRun,
    space: SearchSpace,
    setup_path: Path,
    metadata: dict[str, object],
) -> dict[str, object]:
    return {
        **_clean_metadata(metadata),
        "car_id": space.car_id,
        # Written while the run was going as `partial: true`, and finished
        # here as false, so a reader can tell a completed run from one that
        # stopped part way rather than guessing from what is missing.
        "partial": False,
        "setup_path": str(setup_path),
        "incumbent": _measurement(run.incumbent),
        "chosen": _measurement(run.chosen) if run.chosen is not None else None,
        "skipped": list(run.skipped),
        "measurements": [_measurement(measurement) for measurement in run.measurements],
        "proposals": [
            {
                "point": list(proposal.point.values),
                "stage": proposal.stage,
                "prediction": {
                    "mean_lap_s": proposal.prediction.mean_lap_s,
                    "radius_s": proposal.prediction.radius_s,
                    "lower_s": proposal.prediction.lower_s,
                },
            }
            for proposal in run.proposals
        ],
        "restorations": [list(point.values) for point in run.restorations],
        "evaluated_count": run.evaluated_count,
        "physical_evaluation_count": run.physical_evaluation_count,
        "certificate": {
            "status": run.certificate.status,
            "confidence": run.certificate.confidence,
            "epsilon_s": run.certificate.epsilon_s,
            "reason": run.certificate.reason,
            "remaining_lower_bound_s": run.certificate.remaining_lower_bound_s,
            "unexplored_count": run.certificate.unexplored_count,
            "assumptions": list(run.certificate.assumptions),
        },
    }


def _measurement(measurement: Measurement) -> dict[str, object]:
    return {
        "point": list(measurement.point.values),
        "mean_lap_s": measurement.mean_lap_s,
        "radius_s": measurement.radius_s,
        "laps": measurement.laps,
        "confidence": measurement.confidence,
    }
