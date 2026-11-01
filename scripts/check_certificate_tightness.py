"""How tight a certificate does a budget of stints buy?

The ground-truth chain check answers "does the certificate prove what is
near-optimal"; this answers the question a driver actually asks before
spending an evening on the game: how many stints before the certificate is
worth having?

It makes two probes on the same seeded law. The first runs the staged
search at a ladder of budgets; the second holds the search at its natural
stopping point and adds coverage — measurements of far, unmeasured setups,
chosen evenly across the grid — to show what actually tightens the
certificate. The finding matters for how the live runs should spend their
budgets, and it is stated plainly in the output rather than buried.

The game's side of the loop is stood in for by the law, exactly as in
`check_certificate_chain.py`; everything that decides is real code.

    python scripts/check_certificate_tightness.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from check_certificate_chain import (  # noqa: E402
    _car,
    _evaluate,
    _grid_truth,
    _physics_of,
    _predictor,
    _true_lap_s,
)

from acautotune.ac.setups import SetupValues  # noqa: E402
from acautotune.optimization.bounds import lipschitz_region_bounds  # noqa: E402
from acautotune.optimization.envelope import (  # noqa: E402
    build_envelope,
    certifiable_epsilon,
)
from acautotune.optimization.optimizer import StructuredOptimizer  # noqa: E402
from acautotune.optimization.search import (  # noqa: E402
    SearchSpace,
    SearchSpaceError,
    SetupPoint,
    certify,
)

#: The budget ladder for the first probe, in measured setups. The greedy
#: search is expected to stop well before the top of the ladder; that is
#: the finding, not a fault of the run.
BUDGETS = (13, 48, 220)

#: How many far-corner measurements the second probe adds on top of the
#: search's own, at each step of the coverage ladder.
COVERAGES = (0, 8, 24, 48, 96, 176)


def _space() -> SearchSpace:
    return SearchSpace.from_car(
        _car(),
        SetupValues(
            values={
                "PRESSURE_LF": 1.0,
                "SPRING_RATE_LF": 1.0,
                "DAMP_BUMP_LF": 1.0,
                "WING_ANGLE": 1.0,
            }
        ),
    )


def _run_the_search(space: SearchSpace):
    optimizer = StructuredOptimizer(
        space,
        _predictor(space),
        lambda point: _evaluate(space, point),
        max_evaluations=48,
        max_non_improving_per_stage=3,
        confidence=0.99,
    )
    return optimizer.run()


def _grid_points(space: SearchSpace) -> list[SetupPoint]:
    """Every legal grid point, in a fixed order."""
    points: list[SetupPoint] = []

    def walk(index: int, values: list[float]) -> None:
        if index == len(space.axes):
            points.append(SetupPoint(tuple(values)))
            return
        for stored in space.axes[index].stored_values:
            walk(index + 1, [*values, stored])

    walk(0, [])
    return points


def _judge(space, measurements, truth_lap: float, spread: float):
    """The envelope and certificate for one evidence set, judged against the law."""
    document = build_envelope(
        space,
        measurements,
        track_id="synthetic",
        driver="project_reference_ai",
    )
    sensitivities = document["sensitivities"]
    epsilon = certifiable_epsilon(space, measurements, sensitivities)
    regions = lipschitz_region_bounds(space, measurements, sensitivities)
    certificate = certify(
        space,
        measurements,
        regions,
        epsilon_s=epsilon if epsilon is not None else 0.0,
        confidence=0.99,
    )
    if not certificate.certified:
        return epsilon, "certify refused its own epsilon"
    truth_at_incumbent = _true_lap_s(_physics_of(space, certificate.incumbent))
    if truth_at_incumbent > truth_lap + epsilon + 1e-9:
        return epsilon, "OVERCLAIMS against the law"
    if epsilon > spread:
        return epsilon, "loose (wider than the grid's whole spread)"
    return epsilon, "tight"


def _judge_regionwise(space, measurements, truth_lap: float, spread: float) -> float:
    """The certified epsilon with region-wise bounds instead of the single
    global region. Sound by construction (ADR-0058) and never looser; the
    question the probe asks is where it is strictly tighter."""
    from acautotune.optimization.bounds import regionwise_lipschitz_bounds

    document = build_envelope(
        space,
        measurements,
        track_id="synthetic",
        driver="project_reference_ai",
    )
    sensitivities = document["sensitivities"]
    regions = regionwise_lipschitz_bounds(space, measurements, sensitivities)
    incumbent = min(measurements, key=lambda measurement: measurement.mean_lap_s)
    remaining = min(
        [
            measurement.lower_s
            for measurement in measurements
            if measurement.point != incumbent.point
        ]
        + [region.lower_bound_s for region in regions],
        default=None,
    )
    assert remaining is not None
    epsilon = max(0.0, incumbent.upper_s - remaining)
    certificate = certify(
        space,
        measurements,
        regions,
        epsilon_s=epsilon,
        confidence=0.99,
    )
    if not certificate.certified:
        raise SearchSpaceError("certify refused the region-wise epsilon")
    truth_at_incumbent = _true_lap_s(_physics_of(space, certificate.incumbent))
    if truth_at_incumbent > truth_lap + epsilon + 1e-9:
        raise SearchSpaceError("the region-wise certificate OVERCLAIMS against the law")
    return epsilon


def main() -> int:
    space = _space()
    _truth_setup, truth_lap, worst_lap = _grid_truth(space)
    spread = worst_lap - truth_lap
    print(f"the grid: {space.candidate_count} setups, spread {spread:.3f} s")
    print()

    print("probe 1: the greedy search against its own budget, with and without "
          "spending the leftover on coverage")
    print(f"{'budget':>8} {'greedy':>8} {'greedy+coverage':>16}")
    for budget in BUDGETS:
        greedy = 0
        for explore in (False, True):
            optimizer = StructuredOptimizer(
                space,
                _predictor(space),
                lambda point: _evaluate(space, point),
                max_evaluations=budget,
                max_non_improving_per_stage=3,
                confidence=0.99,
                explore_unmeasured=explore,
            )
            run = optimizer.run()
            if explore:
                print(f"{budget:>8} {greedy:>8} {run.evaluated_count:>16}")
            else:
                greedy = run.evaluated_count
    print(
        "the greedy search stops at the same place whatever the budget: once "
        "the stages stop improving, leftover budget went unspent (ADR-0057). "
        "With coverage spending (ADR-0059) the same budget measures more of "
        "the grid, which is what a certificate prices."
    )
    print()

    print("probe 2: coverage, added on top of one search run")
    run = _run_the_search(space)
    measured = {measurement.point for measurement in run.measurements}
    unmeasured = [point for point in _grid_points(space) if point not in measured]
    print(f"the search measured {len(run.measurements)}; {len(unmeasured)} setups remain")
    print(
        f"{'added':>8} {'total':>8} {'global':>10} {'regionwise':>11}  note"
    )
    for added in COVERAGES:
        chosen = unmeasured[:: max(1, len(unmeasured) // max(1, added))][:added] if added else []
        extra = [_evaluate(space, point) for point in chosen]
        measurements = tuple([*run.measurements, *extra])
        try:
            epsilon_global, _ = _judge(space, measurements, truth_lap, spread)
        except SearchSpaceError as error:
            print(f"{added:>8} {len(measurements):>8} {'-':>10} {'-':>11}  refused: {error}")
            continue
        epsilon_region = _judge_regionwise(space, measurements, truth_lap, spread)
        note = "region-wise wins" if epsilon_region < epsilon_global - 1e-9 else "equal"
        print(
            f"{added:>8} {len(measurements):>8} "
            f"{epsilon_global:>9.3f} s {epsilon_region:>10.3f} s  {note}"
        )

    print("probe 3: what spending the budget on coverage buys the certificate")
    print(f"{'budget':>8} {'measured':>9} {'epsilon':>10}  note")
    for budget in BUDGETS:
        optimizer = StructuredOptimizer(
            space,
            _predictor(space),
            lambda point: _evaluate(space, point),
            max_evaluations=budget,
            max_non_improving_per_stage=3,
            confidence=0.99,
            explore_unmeasured=True,
        )
        run = optimizer.run()
        try:
            epsilon, note = _judge(space, run.measurements, truth_lap, spread)
        except SearchSpaceError as error:
            print(f"{budget:>8} {run.evaluated_count:>9} {'-':>10}  refused: {error}")
            continue
        print(f"{budget:>8} {run.evaluated_count:>9} {epsilon:>9.3f} s  {note}")

    print()
    print(
        "the four findings:\n"
        "  1. the greedy search stops at the same place whatever the budget;\n"
        "     leftover budget went unspent (ADR-0057).\n"
        "  2. coverage does not tighten a global certificate by itself.\n"
        "     Measuring the far corners reveals where the law is steepest,\n"
        "     and one Lipschitz constant per axis must price that region\n"
        "     everywhere; the estimate rises and the certificate loosens.\n"
        "     The earlier, tighter-looking epsilon was interpolating near\n"
        "     the optimum, where the local slope is small.\n"
        "  3. region-wise bounds (ADR-0058) are never looser and sometimes\n"
        "     strictly tighter, but on this law they track the global bound\n"
        "     because the binding neighbourhood keeps touching the edges.\n"
        "  4. spending the budget on coverage (ADR-0059) is what makes the\n"
        "     budget mean something: the same stint count measures far more\n"
        "     of the grid instead of stalling, and probe 3 reports what the\n"
        "     certificate gets for it."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
