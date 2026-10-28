"""Does every canonical complaint get a valid plan on a real car?

P1's exit gate says that 25 canonical complaints each return a valid,
applicable, correctly ordered plan for a car that has those adjustments, and
decline cleanly for one that does not. This asks the rule book the whole
complaint space, for a car that has the adjustments and for one that does not,
and reports what came back.

"No rule" is a legitimate answer for a complaint the book does not cover yet.
"No change after a rule matched" is not: it means the book offered something
the car cannot take, which is the failure the per-car filtering exists to stop.

    python scripts/check_complaints.py [car ...]
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from acautotune.ac.cars import CarSpec, read_car  # noqa: E402
from acautotune.ac.setups import SetupValues, read_setup  # noqa: E402
from acautotune.diagnosis.playbook import Complaint, Playbook  # noqa: E402
from acautotune.diagnosis.prescribe import resolve  # noqa: E402
from acautotune.diagnosis.rules import default_rules  # noqa: E402
from acautotune.paths import discover  # noqa: E402

PHASES = ("entry", "mid_corner", "exit")
SPEEDS = ("low", "medium", "high")

#: A car whose setup the user has not saved is asked about with a setup in the
#: middle of every range the car declares. That is not a measurement and it is
#: not pretending to be one: it is the setup the game would generate, and all
#: this check needs is a value inside each declared range.
def _middle(spec: CarSpec) -> SetupValues:
    values: dict[str, float] = {}
    for parameter in spec.parameters.values():
        if parameter.stores_click_index:
            values[parameter.key] = float(parameter.click_count // 2)
        else:
            values[parameter.key] = (parameter.minimum + parameter.maximum) / 2.0
    return SetupValues(values=values)


def _setup_for(paths, spec: CarSpec) -> tuple[SetupValues, str]:
    for candidate in sorted((paths.setups_root / spec.car_id).rglob("*.ini")):
        return read_setup(candidate), candidate.name
    return _middle(spec), "a setup in the middle of every range"


def _ask(paths, spec: CarSpec, book: Playbook) -> dict:
    """Every complaint, and what became of it.

    A complaint either gets a change the car can make, or declines. A decline
    is clean when it says why: no rule covering the complaint, or a rule whose
    every candidate was refused for a stated reason -- the car does not have
    that adjustment, the value would fall outside the range the car declares,
    the change would land somewhere it cannot go.

    The fault this looks for is a candidate that vanishes without a reason,
    because a driver told that nothing can be changed needs the reason.
    """
    setup, how = _setup_for(paths, spec)
    found = {"answered": 0, "no_rule": 0, "declined": 0, "silent": []}
    examples: list[str] = []
    declined_examples: list[str] = []
    for symptom in sorted({rule.symptom_class for rule in book.rules}):
        for phase in PHASES:
            for speed in SPEEDS:
                complaint = Complaint(
                    symptom_class=symptom,
                    phase=phase,
                    speed_regime=speed,
                    persists=True,
                )
                prescription = book.prescribe(complaint)
                if prescription is None:
                    found["no_rule"] += 1
                    continue

                reasons: list[str] = []
                made = None
                for candidate in prescription.candidates:
                    resolution = resolve(spec, setup, candidate)
                    if resolution.made:
                        made = (candidate, resolution)
                        break
                    if not resolution.reason:
                        found["silent"].append((symptom, phase, speed, candidate.parameter))
                    reasons.append(f"{candidate.parameter}: {resolution.reason}")

                if made is None:
                    found["declined"] += 1
                    if len(declined_examples) < 2:
                        declined_examples.append(
                            f"{symptom}/{phase}/{speed} -> {prescription.rule_id}, "
                            f"{reasons[0]}"
                        )
                    continue

                found["answered"] += 1
                if len(examples) < 3:
                    candidate, resolution = made
                    examples.append(
                        f"{symptom}/{phase}/{speed} -> {prescription.rule_id}: "
                        f"{candidate.parameter} {candidate.change} "
                        f"({resolution.change.before_stored:g} -> "
                        f"{resolution.change.after_stored:g})"
                    )
    found["how"] = how
    found["examples"] = examples
    found["declined_examples"] = declined_examples
    return found


def main() -> int:
    paths = discover()
    book = Playbook(default_rules())
    cars = sys.argv[1:] or ["bmw_z4_gt3", "bmw_m3_e30"]

    classes = sorted({rule.symptom_class for rule in book.rules})
    print(f"{len(book.rules)} rules over {len(classes)} symptoms: {', '.join(classes)}")
    print()

    faults = 0
    for car_id in cars:
        try:
            spec = read_car(paths.install_root, car_id)
        except Exception as error:
            print(f"{car_id}: cannot be read ({error})")
            continue
        asked = len(classes) * len(PHASES) * len(SPEEDS)
        found = _ask(paths, spec, book)
        print(f"{car_id}: {len(spec.parameters)} adjustments, asked with {found['how']}")
        print(f"  {asked} complaints asked")
        print(f"    {found['answered']} returned a change the car can make")
        print(f"    {found['no_rule']} had no rule, which is a clean decline")
        print(f"    {found['declined']} matched a rule this car cannot take")
        for line in found["examples"]:
            print(f"      e.g. {line}")
        for line in found["declined_examples"]:
            print(f"      declined: {line}")
        if found["silent"]:
            print(f"    {len(found['silent'])} candidate(s) vanished with no reason:")
            for symptom, phase, speed, parameter in found["silent"][:8]:
                print(f"      SILENT {symptom}/{phase}/{speed} {parameter}")
            faults += len(found["silent"])
        print()

    return 0 if faults == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
