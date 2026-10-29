"""Ask the live model to read a set of realistic driver complaints.

The conversation is only as good as what it hears. Before the rule book can be
right, the complaint has to be the complaint: "it won't turn in" and "the back
steps out" are different cars, and a reader that confuses them gives confident
advice about the wrong problem.

This is a check and not a test. It needs a model that answers, it costs a
request per line, and its answers are not deterministic, so it does not belong
in the suite. Run it when the prompt changes:

    python scripts/check_intake.py

Run it more than once before believing a miss: a phrase that reads one way on
one pass and another on the next is an ambiguous phrase, and the useful thing
to do with it is to make the phrase clearer or to accept both readings, not to
change the prompt until one run comes out the way it was expected to.

The exit code is the number of complaints read as something else.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from acautotune.assistant.client import LlmSettings  # noqa: E402
from acautotune.assistant.intake import IntakeError, intake  # noqa: E402

#: What a driver says, and the symptom the rule book should be keyed on.
#: The phase is checked where the complaint names it and left alone where it
#: does not, because a reader is not wrong to call an unnamed phase "any".
#:
#: A complaint that is genuinely ambiguous accepts more than one reading.
#: "Nervous and darty on the straights" is a stability complaint, and it could
#: be alignment (balance) or the car moving on its suspension (ride); forcing
#: one would encode this file's preference as the truth. What matters is that
#: the reading is one of the plausible ones and not something else entirely.
#:
#: The same applies where the rule book holds two classes for one thing. A car
#: that snaps on a lift is read as oversteer or as over_rotation, and the book
#: has a rule under each name, so both are right and the check accepts both.
CASES: tuple[tuple[str, tuple[str, ...], str | None], ...] = (
    ("the front washes out when i turn in, slow corners, every lap", ("understeer",), "entry"),
    ("it pushes wide in the middle of the corner, all the fast ones", ("understeer",), "mid_corner"),
    ("i can't get on the power out of the hairpin, it just pushes", ("understeer",), "exit"),
    ("the back steps out when i get on the throttle out of slow corners", ("oversteer",), "exit"),
    ("it snaps on me when i lift off in fast corners", ("oversteer", "over_rotation"), None),
    ("the rear feels loose mid corner at high speed", ("oversteer",), "mid_corner"),
    ("i keep locking the front left under braking", ("lockups",), None),
    ("the fronts lock up every time i brake hard", ("lockups",), None),
    ("the car bottoms out through the fast dip, every lap", ("ride",), None),
    ("the tyres go off after four laps and the car starts sliding", ("thermal",), None),
    ("the car feels nervous and darty on the straights, no confidence", ("balance", "ride"), None),
)

#: Complaints that say too little to key on, and should come back as a question
#: rather than as a confident symptom.
VAGUE: tuple[str, ...] = (
    "the car feels bad",
    "something is wrong with it",
)


def main() -> int:
    candidates = LlmSettings.candidates()
    if not candidates:
        print("no model on this machine answers, so there is nothing to check")
        return 1
    print(f"asking {', '.join(candidate.model for candidate in candidates)}")
    print()

    wrong = 0
    for said, symptoms, phase in CASES:
        try:
            heard = intake(candidates, said)
        except IntakeError as error:
            print(f"  READ AS NOTHING : {said}")
            print(f"                    {error}")
            wrong += 1
            continue
        found = heard.complaint
        symptom_ok = found.symptom_class in symptoms
        phase_ok = phase is None or found.phase == phase
        mark = "ok   " if symptom_ok and phase_ok else "WRONG"
        if not (symptom_ok and phase_ok):
            wrong += 1
        print(f"  {mark} {said}")
        print(
            f"        read as {found.symptom_class}/{found.phase}/{found.speed_regime}"
            f"   wanted {'|'.join(symptoms)}/{phase or 'any'}"
        )
        if heard.asks_for_something_open:
            print(f"        would ask: {heard.question}")

    print()
    print("complaints that say too little, which should come back as a question:")
    for said in VAGUE:
        try:
            heard = intake(candidates, said)
        except IntakeError as error:
            print(f"  refused: {said!r} -- {error}")
            continue
        state = "would ask" if heard.asks_for_something_open else "would ANSWER"
        print(f"  {state}: {said!r} read as {heard.complaint.symptom_class}"
              f"/{heard.complaint.phase}/{heard.complaint.speed_regime}")
        if not heard.asks_for_something_open:
            wrong += 1

    print()
    total = len(CASES) + len(VAGUE)
    print(f"{total - wrong} of {total} read as they should")
    return wrong


if __name__ == "__main__":
    sys.exit(main())
