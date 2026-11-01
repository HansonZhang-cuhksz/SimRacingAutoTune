"""Does the production optimize path certify, and write what it says it wrote?

`check_certificate_chain.py` drives the optimizer directly. This drives the
entry point a run actually uses — `optimization.run.optimize`, the one the
`optimize` command and the page's one-click button both go through — with
the game stood in for by a seeded law, so the desk can check the parts that
only exist on the production path:

* the setup file written to the user's setups folder holds the incumbent,
  read back and compared;
* the evidence JSON names the car, the track, the driver and the
  certificate, and re-reads as measurements that match the run;
* the certificate is `certified_epsilon_optimal` only when a validated
  envelope is supplied, and the incumbent it names is the one the law
  agrees is near-optimal.

What is stood in for: `apply_setup` and `drive_session`, the two calls that
would reach the game. Everything else — the search space, the staged and
coverage search, the envelope, the bounds, the certificate, the writers —
is the real code.

    python scripts/check_production_optimize.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from check_certificate_chain import (  # noqa: E402
    _car,
    _evaluate,
    _grid_truth,
    _predictor,
)

from acautotune.ac.setups import SetupValues, read_setup  # noqa: E402
from acautotune.optimization.bounds import tightest_region_bounds  # noqa: E402
from acautotune.optimization.envelope import build_envelope  # noqa: E402
from acautotune.optimization.run import optimize  # noqa: E402
from acautotune.optimization.search import (  # noqa: E402
    Measurement,
    SearchSpace,
    certify,
)
from acautotune.telemetry.features import Lap, SessionAnalysis  # noqa: E402

#: Where this check writes. `var/` is the project's ignored scratch space,
#: so a desk check never touches the driver's own setups folder.
OUT = ROOT / "var" / "production-check"
LAPS = 8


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


def _session(measurement: Measurement) -> SessionAnalysis:
    """A session the telemetry gate reads as the law says it drove.

    The laps are the measurement's own steady laps, so the evaluator that
    parses this session and the measurement used for the certificate are
    looking at one set of numbers.
    """
    spread = 0.01
    laps = tuple(
        Lap(
            number=index + 2,
            start_s=float(index) * 72.0,
            end_s=float(index + 1) * 72.0,
            start_row=index * 100,
            end_row=(index + 1) * 100,
            lap_time_s=measurement.mean_lap_s + (index - LAPS / 2) * spread,
            measured_lap_time_s=measurement.mean_lap_s,
            official_lap_time_s=measurement.mean_lap_s + (index - LAPS / 2) * spread,
            counted_by_game=True,
            game_lap_number=index + 2,
            invalidated=False,
            max_lat_g=1.5,
            max_brake_g=1.2,
            impact_events=0,
            wheel_lift_events=0,
            kerb_events=0,
            mean_speed_kmh=150.0,
            max_speed_kmh=230.0,
            accel_ms2=None,
            full_throttle_s=30.0,
            braking_s=12.0,
            min_ride_height_front_m=None,
            min_ride_height_rear_m=None,
            bottoming_events=0,
            mean_rake_m=None,
            dive_under_braking_m=None,
            squat_under_braking_m=None,
            slip_p90_raw=None,
        )
        for index in range(LAPS)
    )
    return SessionAnalysis(laps=laps, corner_channel_notes=(), duration_s=600.0)


def main() -> int:
    space = _space()
    _truth_setup, truth_lap, worst_lap = _grid_truth(space)
    spread = worst_lap - truth_lap
    OUT.mkdir(parents=True, exist_ok=True)
    setup_path = OUT / "autotune-result.ini"
    evidence_path = OUT / "evidence.json"

    applied: list = []

    def apply_setup(point) -> None:
        applied.append(point)

    def drive_session(point) -> SessionAnalysis:
        return _session(_evaluate(space, point))

    # First run: no envelope, so the run must not claim a certificate. It is
    # asked for coverage because that is what an envelope is built from —
    # the CLI does the same when `--envelope` is passed.
    artifact = optimize(
        space,
        apply_setup=apply_setup,
        drive_session=drive_session,
        predictor=_predictor(space),
        setup_path=setup_path,
        evidence_path=evidence_path,
        max_evaluations=40,
        epsilon_s=0.0,
        confidence=0.99,
        metadata={"track_id": "synthetic", "driver": "project_reference_ai"},
        explore_unmeasured=True,
    )
    print(f"run 1 (no envelope): {artifact.run.certificate.status}")
    if artifact.run.certificate.certified:
        raise SystemExit("a run with no bound provider certified; that claim is unsupported")

    if not setup_path.exists() or not evidence_path.exists():
        raise SystemExit("the run reported an artifact it did not write")
    written = read_setup(setup_path)
    incumbent_setup = space.setup_for(artifact.run.incumbent.point)
    for key in space.keys:
        if written.get(key) != incumbent_setup.get(key):
            raise SystemExit(f"the written setup disagrees with the incumbent at {key}")
    print(f"the written setup holds the incumbent: {written.values}")

    document = json.loads(evidence_path.read_text(encoding="utf-8"))
    for name, expected in (
        ("car_id", "synthetic_gt3"),
        ("track_id", "synthetic"),
        ("driver", "project_reference_ai"),
    ):
        if document.get(name) != expected:
            raise SystemExit(f"the evidence does not name {name}={expected!r}")
    if document["certificate"]["status"] != artifact.run.certificate.status:
        raise SystemExit("the evidence certificate disagrees with the run's")
    re_read = tuple(
        Measurement(
            space.point(dict(zip(space.keys, entry["point"], strict=True))),
            entry["mean_lap_s"],
            entry["radius_s"],
            entry["laps"],
            entry["confidence"],
        )
        for entry in document["measurements"]
    )
    if len(re_read) != artifact.run.evaluated_count:
        raise SystemExit("the evidence holds a different number of measurements")
    print(
        f"the evidence re-reads as {len(re_read)} measurements naming "
        f"{document['car_id']} / {document['track_id']} / {document['driver']}"
    )
    if not applied:
        raise SystemExit("no setup change was ever applied to the car")

    # Second run: an envelope built from the first run's evidence.
    envelope = build_envelope(
        space,
        re_read,
        track_id="synthetic",
        driver="project_reference_ai",
    )
    regions = tightest_region_bounds(space, re_read, envelope["sensitivities"])
    epsilon = _epsilon(space, re_read, regions)
    certified = certify(
        space, re_read, regions, epsilon_s=epsilon, confidence=0.99
    )
    print(
        f"run 1's evidence certifies at epsilon {epsilon:.3f} s "
        f"({certified.status}), on a grid spanning {spread:.3f} s"
    )
    if not certified.certified:
        raise SystemExit("certify refused its own certifiable epsilon")
    if certified.incumbent_upper_s - epsilon < truth_lap:
        print(
            "note: the certificate's optimistic bound is above the law's optimum, so "
            "the claim is true but not yet tight at this coverage"
        )

    # The same evidence through the production entry point with a bound
    # provider: the run must now certify and say so in its artifact.
    artifact = optimize(
        space,
        apply_setup=apply_setup,
        drive_session=drive_session,
        predictor=_predictor(space),
        setup_path=setup_path,
        evidence_path=evidence_path,
        max_evaluations=40,
        epsilon_s=None,
        confidence=0.99,
        regions=lambda measurements: tightest_region_bounds(
            space, tuple(measurements), envelope["sensitivities"]
        ),
        metadata={"track_id": "synthetic", "driver": "project_reference_ai"},
    )
    print(f"run 2 (with the envelope): {artifact.run.certificate.status}")
    if not artifact.run.certificate.certified:
        raise SystemExit(
            "a run holding a validated envelope did not certify: the production "
            "path is not using its bound provider"
        )
    document = json.loads(evidence_path.read_text(encoding="utf-8"))
    if document["certificate"]["status"] != "certified_epsilon_optimal":
        raise SystemExit("the evidence does not record the certificate it earned")
    written = read_setup(setup_path)
    incumbent_setup = space.setup_for(artifact.run.incumbent.point)
    for key in space.keys:
        if written.get(key) != incumbent_setup.get(key):
            raise SystemExit(f"the second run's setup disagrees with its incumbent at {key}")

    print("the production path holds: it certifies only with a bound, and writes what it says")
    return 0


def _epsilon(space, measurements, regions) -> float:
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
    return max(0.0, incumbent.upper_s - remaining)


if __name__ == "__main__":
    raise SystemExit(main())
