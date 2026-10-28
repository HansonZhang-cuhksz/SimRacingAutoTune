# ADR-0018 — The driver is left with the fastest setup the loop found

- Status: accepted
- Date: 2026-10-28
- Decided by: what the search is for

## Context

The loop changes one thing at a time and checks the change against the
prediction the rule made. That says whether the mechanism held: whether the
understeer fell, whether the bottoming stopped.

The lap time is the objective of the search, and the two are not the same
thing. A change can move the measures the way the rule said and still make
the car slower, and a search that leaves the driver with the last change it
tried has not found anything: it has found the last thing it did.

The atlas had the fields for the lap time and the pace, and the standalone
check filled them, but the loop's own verification did not, so the rounds
the program drove itself were recorded without the number that says what
they were worth.

## Decision

Every round records the lap time and the pace it was measured at, and the
atlas names the fastest run of that car at that track.

The loop ends by writing that setup to a new file in the user's own setups
folder, and, when the driver asked for the setup to be written to the file
the game keeps, by leaving the game with it. The setup the driver is left
with is the fastest one that was measured, and not the last one that was
tried.

The lap time and the pace are printed with the verdict, because the pace is
what says whether the difference can be believed: a car that went faster
because it was driven better is not a confirmed hypothesis.

## Consequences

- The deliverable of the search is a setup, named by the lap time it was
  measured at, and not a list of changes.
- A change that made the car slower is visible even when its mechanism
  held, and the next prescription can be made with that in hand.
- The pace travels with the lap time, so a fast round that was a fluke is
  distinguishable from a fast round that was driven well.
- A round that was not timed is not a candidate for the fastest, because it
  says nothing about how fast the car was.
- The atlas now holds, for every round the program drove: the measures, the
  verdict, the lap times, the pace and the setup the round ran.
