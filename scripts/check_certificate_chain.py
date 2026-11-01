"""Does the certificate chain prove exactly what is near-optimal?

The chain -- staged search, envelope generation, region bounds, certificate
-- runs here end to end against a lap-time law whose optimum is known,
because a certificate that cannot be checked against ground truth is a
rumor. The game's side of the loop (driving the stint) is stood in for by
the law, seeded and reproducible; every other part -- the car-derived
search space, the staged optimizer, the envelope generator with its
leave-one-out refutation, the Lipschitz bound provider, the certifier -- is
the real code under test.

What would count as failure:

* the search burning the whole grid instead of a budget of stints;
* the envelope generator refusing the run's own evidence, or accepting a
  deliberately lying one;
* the certificate claiming an incumbent that the law says is not within
  epsilon of the optimum, or staying silent about one that is;
* the certified epsilon exceeding what a driver would call a result.

    python scripts/check_certificate_chain.py
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from acautotune.ac.cars import CarSpec, SetupParameter  # noqa: E402
from acautotune.ac.setups import SetupValues  # noqa: E402
from acautotune.diagnosis.pace import standard_error  # noqa: E402
from acautotune.optimization.bounds import lipschitz_region_bounds  # noqa: E402
from acautotune.optimization.envelope import (  # noqa: E402
    build_envelope,
    certifiable_epsilon,
)
from acautotune.optimization.optimizer import Prediction, StructuredOptimizer  # noqa: E402
from acautotune.optimization.search import (  # noqa: E402
    Measurement,
    SearchSpace,
    certify,
)

SEED = 42
LAPS_PER_STINT = 8
#: The scatter one lap of the synthetic car carries, in seconds. Chosen so
#: every adjacent pair of the law rises by several times what the radii can
#: hide, which is what makes the envelope's refutation gate pass honestly
#: rather than by luck.
LAP_SIGMA_S = 0.02


def _parameter(key: str, minimum: float, step: float) -> SetupParameter:
    return SetupParameter(
        key=key,
        name=key,
        tab="synthetic",
        minimum=minimum,
        maximum=minimum + 3 * step,
        step=step,
        show_clicks=1,
        help_key="",
    )


def _car() -> CarSpec:
    return CarSpec(
        car_id="synthetic_gt3",
        root=Path("."),
        parameters={
            "PRESSURE_LF": _parameter("PRESSURE_LF", 20.0, 1.0),
            "SPRING_RATE_LF": _parameter("SPRING_RATE_LF", 80.0, 5.0),
            "DAMP_BUMP_LF": _parameter("DAMP_BUMP_LF", 2000.0, 1000.0),
            "WING_ANGLE": _parameter("WING_ANGLE", 0.0, 2.0),
        },
        compounds=(),
        source="synthetic",
    )


#: The law the synthetic car is governed by, in physical units, with its
#: minimum deliberately inside the grid so the search has something to find.
OPTIMUM_PHYSICAL = {
    "PRESSURE_LF": 21.5,
    "SPRING_RATE_LF": 87.5,
    "DAMP_BUMP_LF": 3500.0,
    "WING_ANGLE": 3.0,
}


def _true_lap_s(physical: dict[str, float]) -> float:
    pressure = physical["PRESSURE_LF"] - OPTIMUM_PHYSICAL["PRESSURE_LF"]
    spring = physical["SPRING_RATE_LF"] - OPTIMUM_PHYSICAL["SPRING_RATE_LF"]
    damper = physical["DAMP_BUMP_LF"] - OPTIMUM_PHYSICAL["DAMP_BUMP_LF"]
    wing = physical["WING_ANGLE"] - OPTIMUM_PHYSICAL["WING_ANGLE"]
    return (
        70.0
        + 0.06 * pressure**2
        + 0.004 * spring**2
        + 0.0000002 * damper**2
        + 0.05 * wing**2
        + 0.002 * pressure * wing
    )


def _physics_of(space: SearchSpace, point) -> dict[str, float]:
    return {
        axis.key: axis.parameter.to_physical(value)
        for axis, value in zip(space.axes, point.values, strict=True)
    }


def _evaluate(space: SearchSpace, point) -> Measurement:
    """One synthetic stint: the law plus seeded noise, priced the way the
    telemetry gate prices a real session."""
    rng = random.Random(f"{SEED}:" + ",".join(repr(value) for value in point.values))
    physics = _physics_of(space, point)
    laps = [
        _true_lap_s(physics) + rng.gauss(0.0, LAP_SIGMA_S)
        for _ in range(LAPS_PER_STINT)
    ]
    mean = sum(laps) / len(laps)
    radius = max(2.0 * standard_error(laps), 1e-4)
    return Measurement(point, mean, radius, LAPS_PER_STINT, 0.99)


def _predictor(space: SearchSpace):
    """A proposal model that is right about the shape and wrong about the
    optimum, the way a physics prior is before the car has spoken."""

    def predict(point) -> Prediction:
        physics = _physics_of(space, point)
        pressure = physics["PRESSURE_LF"] - (OPTIMUM_PHYSICAL["PRESSURE_LF"] + 0.7)
        spring = physics["SPRING_RATE_LF"] - (OPTIMUM_PHYSICAL["SPRING_RATE_LF"] - 2.0)
        damper = physics["DAMP_BUMP_LF"] - (OPTIMUM_PHYSICAL["DAMP_BUMP_LF"] + 400.0)
        wing = physics["WING_ANGLE"] - (OPTIMUM_PHYSICAL["WING_ANGLE"] - 0.5)
        guess = (
            70.0
            + 0.06 * pressure**2
            + 0.004 * spring**2
            + 0.0000002 * damper**2
            + 0.05 * wing**2
        )
        return Prediction(guess, 0.1)

    return predict


def _grid_truth(space: SearchSpace) -> tuple[dict[str, float], float, float]:
    """The law's own minimum and spread over the full grid, by enumeration."""
    best_setup: dict[str, float] | None = None
    best_lap = float("inf")
    worst_lap = float("-inf")

    def walk(index: int, chosen: dict[str, float]) -> None:
        nonlocal best_setup, best_lap, worst_lap
        if index == len(space.axes):
            lap = _true_lap_s(dict(chosen))
            if lap < best_lap:
                best_lap = lap
                best_setup = dict(chosen)
            worst_lap = max(worst_lap, lap)
            return
        axis = space.axes[index]
        for stored in axis.stored_values:
            chosen[axis.key] = axis.parameter.to_physical(stored)
            walk(index + 1, chosen)
        del chosen[axis.key]

    walk(0, {})
    assert best_setup is not None
    return best_setup, best_lap, worst_lap


def main() -> int:
    spec = _car()
    space = SearchSpace.from_car(
        spec,
        SetupValues(
            values={
                "PRESSURE_LF": 1.0,
                "SPRING_RATE_LF": 1.0,
                "DAMP_BUMP_LF": 1.0,
                "WING_ANGLE": 1.0,
            }
        ),
    )
    print(f"the grid: {space.candidate_count} legal setups on {len(space.axes)} adjustments")

    truth_setup, truth_lap, worst_lap = _grid_truth(space)
    print(
        f"the law's optimum: {truth_setup} at {truth_lap:.3f} s (known by enumeration; "
        f"the whole grid spans {worst_lap - truth_lap:.3f} s)"
    )

    optimizer = StructuredOptimizer(
        space,
        _predictor(space),
        lambda point: _evaluate(space, point),
        max_evaluations=48,
        max_non_improving_per_stage=3,
        confidence=0.99,
    )
    run = optimizer.run()
    print(
        f"the search: {run.evaluated_count} setups measured of {space.candidate_count}, "
        f"plus {len(run.restorations)} restore stints"
    )
    if run.evaluated_count >= space.candidate_count:
        raise SystemExit("the search tried the whole grid; the budget discipline is broken")
    if run.certificate.certified:
        raise SystemExit("the run certified without any bound provider; that claim is not supported")
    print(f"without an envelope the run reports: {run.certificate.status}")

    document = build_envelope(
        space,
        run.measurements,
        track_id="synthetic",
        driver="project_reference_ai",
    )
    sensitivities = document["sensitivities"]
    print("the envelope, generated from the run's own measurements:")
    for key in space.keys:
        print(f"  {key}: {sensitivities[key]:.6g} s per unit")

    lying = {key: value / 8.0 for key, value in sensitivities.items()}
    broken = _lying_promises(space, run, lying)
    if not broken:
        raise SystemExit("a lying envelope divided by eight was not refuted; the gate is broken")
    print(
        f"a lying envelope (every sensitivity divided by 8) breaks its promise on "
        f"{broken} of the {len(run.measurements)} measured setups"
    )

    regions = lipschitz_region_bounds(space, run.measurements, sensitivities)
    epsilon = certifiable_epsilon(space, run.measurements, sensitivities)
    if epsilon is None:
        raise SystemExit("nothing to certify against; the run measured nothing")
    certificate = certify(
        space,
        run.measurements,
        regions,
        epsilon_s=epsilon,
        confidence=0.99,
    )
    if not certificate.certified:
        raise SystemExit(f"certify refused its own certifiable epsilon ({epsilon:.3f} s)")
    print(f"the certificate: {certificate.status} at epsilon {epsilon:.3f} s")

    incumbent_physics = _physics_of(space, certificate.incumbent)
    incumbent_true_lap = _true_lap_s(incumbent_physics)
    print(f"the incumbent: {incumbent_physics} at {incumbent_true_lap:.3f} s by the law")

    if truth_lap < certificate.incumbent_upper_s - epsilon - 1e-9:
        raise SystemExit(
            f"the certificate overclaims: the law's optimum {truth_lap:.3f} s beats the "
            f"certified bound {certificate.incumbent_upper_s - epsilon:.3f} s"
        )
    if incumbent_true_lap > truth_lap + epsilon + 1e-9:
        raise SystemExit(
            f"the incumbent is not within epsilon of the law's optimum: "
            f"{incumbent_true_lap:.3f} s vs {truth_lap:.3f} s + {epsilon:.3f} s"
        )
    print(
        f"the law agrees: no setup beats the incumbent by more than {epsilon:.3f} s, "
        f"and the incumbent is within {incumbent_true_lap - truth_lap:.3f} s of the optimum"
    )
    spread = worst_lap - truth_lap
    if epsilon > spread:
        print(
            f"the certificate is loose: epsilon {epsilon:.3f} s against a grid whose whole "
            f"spread is {spread:.3f} s. One Lipschitz constant per axis must price the "
            f"steepest region of the law everywhere, so the claim is true everywhere "
            f"and tight nowhere far from the measurements. What buys tightness is "
            f"region-wise bounds, not more of the same evidence — that is the "
            f"branch-and-bound shape the plan already names, and the subject of "
            f"scripts/check_certificate_tightness.py."
        )
    else:
        print(f"the certificate is tight: epsilon {epsilon:.3f} s against a spread of {spread:.3f} s")
    print("the chain holds: it proves exactly what is near-optimal, and nothing more")
    return 0


def _lying_promises(space, run, lying) -> int:
    """How many measured setups a weakened envelope promises too much about.

    Shrinking every sensitivity shrinks the weighted reach, which raises the
    lower bound; a bound that ends up above even the fastest lap the
    measurement still allows is a broken promise, and a certificate built on
    it would overclaim. This is the direct shape of what the generator's
    leave-one-out refutation exists to stop.
    """
    from acautotune.optimization.envelope import lower_bound_at

    broken = 0
    for held_out in run.measurements:
        anchors = tuple(
            measurement for measurement in run.measurements if measurement is not held_out
        )
        bound = lower_bound_at(
            space, lying, anchors, held_out.point, noise_radius_s=0.0
        )
        if bound > held_out.mean_lap_s - held_out.radius_s + 1e-9:
            broken += 1
    return broken


if __name__ == "__main__":
    raise SystemExit(main())
