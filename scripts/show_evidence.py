"""Read an optimization evidence file and print what it actually measured.

The `optimize` command prints its certificate at the end of a run, but the
evidence file is the durable record and a driver should be able to read it
without taking anyone's word for the result. This prints, for one car and
track: every setup the run measured with its lap-time mean and confidence
radius, the sensitivities the envelope generator would derive from those
pairs, and the certificate the evidence can support.

    python scripts/show_evidence.py bmw_z4_gt3 magione

    python scripts/show_evidence.py bmw_z4_gt3 magione PRESSURE_LF,PRESSURE_RF

The second form names the domain by hand, for evidence written before the
domain was recorded in the file.

Read-only. It never touches the game or the evidence file.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from acautotune.ac.cars import read_car  # noqa: E402
from acautotune.ac.setups import last_setup_path, read_setup  # noqa: E402
from acautotune.optimization.bounds import tightest_region_bounds  # noqa: E402
from acautotune.optimization.envelope import (  # noqa: E402
    build_envelope,
    certifiable_epsilon,
    read_evidence_measurements,
)
from acautotune.optimization.search import (  # noqa: E402
    SearchSpace,
    SearchSpaceError,
    certify,
)
from acautotune.paths import discover  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4):
        print(__doc__)
        return 2
    car_id, track_id = argv[1], argv[2]
    named = (
        tuple(part.strip().upper() for part in argv[3].split(",") if part.strip())
        if len(argv) == 4
        else ()
    )
    paths = discover()
    evidence_path = ROOT / "var" / "optimization" / f"{car_id}__{track_id}.json"
    if not evidence_path.exists():
        print(f"no evidence at {evidence_path}")
        return 1
    document = json.loads(evidence_path.read_text(encoding="utf-8"))
    domain = named or tuple(document.get("search_domain") or ())
    spec = read_car(paths.install_root, car_id)
    setup = read_setup(last_setup_path(paths.setups_root, car_id))
    space = SearchSpace.from_car(spec, setup, keys=domain or None)

    print(f"{car_id} at {track_id}")
    print(f"  domain: {', '.join(space.keys)}")
    print(f"  grid: {space.candidate_count:,} setups")
    measurements = read_evidence_measurements(
        evidence_path,
        space=space,
        car_id=car_id,
        track_id=track_id,
        driver=document.get("driver", "project_reference_ai"),
    )
    print(f"  measured: {len(measurements)} setups")
    heard = document.get("behaviour") or []
    if heard:
        print()
        print("  what the car said after each stint, and what the rule book made of it:")
        for entry in heard:
            symptom = entry.get("symptom") or entry.get("heard") or "-"
            if entry.get("parameter"):
                print(
                    f"    {tuple(entry['point'])}: {symptom} -> {entry['parameter']} "
                    f"{entry.get('direction', '')} ({entry.get('rule', '')})"
                )
                if entry.get("mechanism"):
                    print(f"      {entry['mechanism']}")
                if entry.get("falsifier"):
                    print(f"      what would show it did not work: {entry['falsifier']}")
            else:
                print(f"    {tuple(entry['point'])}: {symptom}")
    print()
    print(f"  {'setup':<40} {'mean':>9} {'radius':>8} {'laps':>5}")
    for measurement in sorted(measurements, key=lambda m: m.mean_lap_s):
        shown = ", ".join(
            f"{key}={value:g}" for key, value in zip(space.keys, measurement.point.values, strict=True)
        )
        print(
            f"  {shown:<40} {measurement.mean_lap_s:>8.3f}s "
            f"{measurement.radius_s:>7.3f}s {measurement.laps:>5}"
        )

    print()
    try:
        envelope = build_envelope(
            space, measurements, track_id=track_id, driver="project_reference_ai"
        )
    except SearchSpaceError as error:
        print(f"the envelope generator refused this evidence: {error}")
        print("the run reported best_measured, and that was the honest answer")
        return 0
    print("  sensitivities, seconds per physical unit:")
    for key in space.keys:
        print(f"    {key:<22} {envelope['sensitivities'][key]:.6g}")

    regions = tightest_region_bounds(space, measurements, envelope["sensitivities"])
    epsilon = certifiable_epsilon(space, measurements, envelope["sensitivities"])
    certificate = certify(
        space,
        measurements,
        regions,
        epsilon_s=epsilon if epsilon is not None else 0.0,
        confidence=0.99,
    )
    print()
    print(f"  certificate: {certificate.status}")
    if epsilon is not None:
        print(f"  epsilon: {epsilon:.3f} s at confidence {certificate.confidence}")
    print(f"  {certificate.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
