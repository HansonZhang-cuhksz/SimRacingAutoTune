"""Run the conversation's whole non-interactive path over a set of complaints.

The conversation is checked one complaint at a time by hand, which is how it was
found that it answered only once in three tries. This runs a set through the
real path -- the model reads the complaint, the rule book prescribes, the facts
are built, the model narrates -- and reports two things about each answer:

  * any number in it that is not one the tool took, which is what the tool
    already refuses to let pass silently;
  * whether it names the adjustment the tool decided on, and which other
    adjustments it names.

The second is reported and not enforced. The name detector in this script is
coarse -- it matches "toe_out_lf" against the prose and misses "left-front
toe-out" -- so it will say "none" for answers that name the change in the words
a mechanic uses. That is why the answers are printed: they have to be read. What
is worth watching is an answer that never names the prescribed change at all
while naming others, because that answer is advice about a different car.

    python scripts/check_answers.py [complaint ...]

It costs two requests per complaint and its answers are not deterministic, so it
is a check and not a test. The exit code is the number of answers that carried a
number the tool did not take.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from acautotune.ac.cars import read_car  # noqa: E402
from acautotune.ac.setups import read_setup  # noqa: E402
from acautotune.assistant.answer import (  # noqa: E402
    answer,
    invented_numbers,
    numbers_in,
)
from acautotune.assistant.client import LlmError, LlmSettings  # noqa: E402
from acautotune.assistant.facts import Material, for_the_driver  # noqa: E402
from acautotune.assistant.intake import IntakeError, intake  # noqa: E402
from acautotune.diagnosis.playbook import Playbook  # noqa: E402
from acautotune.diagnosis.prescribe import resolve  # noqa: E402
from acautotune.diagnosis.rules import default_rules  # noqa: E402
from acautotune.paths import discover  # noqa: E402
from acautotune.telemetry.balance import measure  # noqa: E402
from acautotune.telemetry.features import analyse  # noqa: E402
from acautotune.telemetry.ingest import read_log  # noqa: E402

DEFAULT_COMPLAINTS = (
    "the front washes out when i turn in, slow corners, every lap",
    "it pushes wide in the middle of the corner, all the fast ones",
    "the back steps out when I get on the throttle out of slow corners",
    "it snaps on me when i lift off in fast corners",
    "i keep locking the front left under braking",
    "the car bottoms out through the fast dip, every lap",
)


def main() -> int:
    paths = discover()
    candidates = LlmSettings.candidates()
    if not candidates:
        print("no model on this machine answers, so there is nothing to check")
        return 1

    logs = sorted((ROOT / "var" / "telemetry").glob("*.csv"))
    usable = []
    for path in reversed(logs):
        try:
            session = analyse(read_log(path))
        except Exception:
            continue
        if session.valid_laps:
            usable.append(path)
            break
    if not usable:
        print("no log holds a counted lap, so there is nothing to build facts from")
        return 1

    log_path = usable[0]
    log = read_log(log_path)
    session = analyse(log)
    spec = read_car(paths.install_root, "bmw_z4_gt3")
    report = measure(log, session, (), spec.damper_zones)
    setup = None
    for candidate in sorted((paths.setups_root / "bmw_z4_gt3").rglob("*.ini")):
        setup = read_setup(candidate)
        break

    book = Playbook(default_rules())
    complaints = sys.argv[1:] or list(DEFAULT_COMPLAINTS)
    print(f"log: {log_path.name}; {len(complaints)} complaints; model "
          f"{', '.join(candidate.model for candidate in candidates)}")
    print()

    faults = 0
    for said in complaints:
        print(f"driver: {said}")
        try:
            heard = intake(candidates, said)
        except (LlmError, IntakeError) as error:
            print(f"  could not be read: {error}")
            faults += 1
            continue

        prescription = book.prescribe(heard.complaint)
        if prescription is None:
            print(f"  no rule covers {heard.complaint.symptom_class}")
            continue
        made = None
        for candidate in prescription.candidates:
            resolution = resolve(spec, setup, candidate)
            if resolution.made:
                made = resolution.change
                break
        if made is None or setup is None:
            print(f"  the car cannot make what {prescription.rule_id} asks for")
            continue

        print(f"  tool: {made.parameter} {made.before_stored:g} -> {made.after_stored:g}"
              f"  ({prescription.rule_id})")
        facts = for_the_driver(
            Material(
                car_id=spec.car_id,
                measurements=tuple(
                    (name, float(value))
                    for name, value in (
                        ("understeer_ratio", report.understeer_ratio),
                        ("front_roll_share", report.front_roll_share),
                        ("braking_front_share", report.braking_front_share),
                        ("power_rear_slip", report.power_rear_slip),
                    )
                    if value is not None
                ),
                laps=len(report.laps),
                change=(
                    f"{made.parameter} {made.before_stored:g} -> "
                    f"{made.after_stored:g}, by the rule {prescription.rule_id}"
                ),
            )
        )
        try:
            text, used = answer(candidates, said, facts)
        except LlmError as error:
            print(f"  no answer: {error}")
            faults += 1
            continue

        made_up = invented_numbers(text, facts)
        print(f"  said ({used.model}): {text}")
        if made_up:
            print(f"  INVENTED NUMBERS: {', '.join(f'{n:g}' for n in made_up)}")
            faults += 1

        # Did it narrate the change the tool made? A model names an adjustment
        # in its own words -- "the left-rear spring" for SPRING_RATE_LR -- so
        # matching the parameter's name alone reports "none" for answers that
        # described the change perfectly well. It can also narrate the change
        # by its two values, which is what the tool printed: "from 75 to 80".
        # Either is narration; neither is not.
        named = [
            parameter.key
            for parameter in spec.parameters.values()
            if parameter.key.lower().replace("_", " ") in text.lower().replace("_", " ")
        ]
        spoken = numbers_in(text)
        by_value = any(
            _close(value, made.before_stored) for value in spoken
        ) and any(_close(value, made.after_stored) for value in spoken)
        how = "by name" if named else ("by its two values" if by_value else "")
        print(f"  the change it narrates: {how or 'not at all'}")
        if named and made.parameter not in named:
            print(f"  NOTE: it never names {made.parameter} while naming others")
            faults += 1
        if not how:
            faults += 1
        print()

    print(f"{faults} faults over {len(complaints)} complaints, counting a number the "
          "tool did not take and a change that was never narrated")
    return faults


def _close(one: float, other: float) -> bool:
    """Whether two numbers are the same to the precision the answer quotes."""
    scale = max(abs(one), abs(other), 1.0)
    return abs(one - other) <= 0.01 * scale


if __name__ == "__main__":
    sys.exit(main())
