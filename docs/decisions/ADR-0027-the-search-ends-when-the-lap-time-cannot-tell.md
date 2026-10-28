# ADR-0027 — The search ends when the lap time cannot tell the change from the driving

- Status: accepted
- Date: 2026-10-28
- Decided by: a run of the loop over four recorded sessions, and the atlas of
  the stints already driven on this car

## Context

`ADR-0019` says the lap time is the report and the car's behaviour is the
signal. The loop acts on both: the verification asks whether the rule's
signature moved, which is the behaviour, and the stopping rule asks whether the
best change left is worth more than the lap time moves on its own, which is the
clock.

The two yardsticks are not the same size, and on this car at this track the
difference decides where the search stops.

The atlas holds four stints of the BMW Z4 GT3 at Magione, with best laps of
72.656 s, 71.990 s, 71.980 s and 71.899 s. Their spread, which is how much the
lap time moves on its own here, is 0.067 s.

The time layer prices the aero on the same car and track from its own tables
and a measured lap (`ADR-0022`): one click of the rear wing is worth 0.033 s, the
front splitter is worth 0.043 s, and one mark of the rear ride height is worth
0.001 s.

So one click of a wing is worth half of what the lap time moves on its own.
The loop changes one thing at a time (`R3`), and one click is the smallest
change it can make, so the stopping rule ends the search there.

## Decision

The stopping rule keeps asking the lap-time question, and the search stops
before the aero stage on this car at this track.

The reason is the deliverable. The driver is left with a setup, and the only
way to know that a setup is faster is the clock. The signature can say that the
mechanism held -- that the toe change did what the rule said the toe change
does -- and it cannot say that the car got quicker. A change worth less than the
noise in the clock cannot be shown to have made the car faster, and a search
that keeps spending stints on such changes is spending them to learn something
it cannot use.

## Consequences

- The loop reaches the stages the time layer cannot price -- the springs, the
  alignment, the dampers -- and stops before the aero. A run of four rounds
  over four recorded sessions ended after three, with the reason printed:
  "the best change left is worth 0.032 s a lap, and the lap time moves 0.436 s
  on its own here, so a stint would measure the driving rather than the car."
- The yardstick in that run is larger than the one from the recorded stints,
  because the run's rounds were slices of one session rather than stints of the
  same car, and a slice that holds a bad lap has a bad best lap. The order of
  magnitude is the same, and it is a yardstick of stints that the atlas will
  hold for a real run.
- The instrument for a value the lap time cannot separate is the sweep
  (`ADR-0024`): several values of one adjustment, the car and the track and the
  reference driver held still, and the difference judged against the spread of
  the sweep's own points. A sweep can find a wing click worth 0.03 s where a
  single stint cannot.
- The rule asks the clock rather than the behaviour, and that is a choice with a
  price. If the owner wants the search to keep going into the aero stage, the
  rule has to change and the question of what a setup is worth has to be asked
  of the behaviour instead. That is a decision to take deliberately, not one to
  make in passing.
