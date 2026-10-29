# ADR-0029 — A measurement beats a rule of thumb

- Status: accepted
- Date: 2026-10-29
- Decided by: reading what the prescription did with a sweep's finding

## Context

A sweep (`ADR-0024`) is one adjustment driven at several values with the car,
the track and the reference driver held still. That is the strongest evidence
the tool can gather: every other kind of measurement it makes changes one thing
and reads the lap time against a previous session, while a sweep compares
values against each other inside one controlled experiment.

The prescription quoted a sweep — "measured here: a sweep on 2026-10-29 drove
PRESSURE_LF at 3 values and 28 was fastest" — and then went on to make its own
choice: one step from where the car was, in the direction the rule asked for.

So the strongest measurement the tool had did not decide anything. The first
live experiment `ADR-0024` commits to is a pressure sweep, and its result would
have been printed and then ignored.

## Decision

Where a sweep found a value clear of its own scatter, that value is what the
tool proposes for that adjustment.

- `Atlas.swept_values` answers, per adjustment, the value a sweep found fastest
  and that cleared the sweep's own scatter.
- `resolve` takes that value as the target instead of one step from the rule,
  and the prescription says the change is to the measured value.
- The other corner of the axle goes to the same value, because the sweep drove
  both corners at that value. Taking one corner from the sweep and the other
  from the rule would leave the car asymmetric, which is what the pair exists to
  avoid.
- A sweep whose difference was inside its own scatter contributes nothing. It
  says those values are not worth separating, which is not the same as saying
  one of them is best.
- A car already at the measured value is not changed again, and the reason says
  why: the value is the sweep's, not the rule's.

The judgement "is this sweep's difference a result" is one function in
`optimization/sweep.py`, used by a sweep that has just run and by a sweep read
back from the atlas, so the two cannot disagree about it.

## Consequences

- The rule book still decides *which* adjustment to make, and the tuning order
  is still the gate. What the sweep decides is the value that adjustment goes
  to. The discipline is untouched and the measurement is used.
- The tool can make a larger change in one round than one step, which is a
  departure from "one change at a time" in appearance and not in fact: the
  sweep already measured every value in between, with everything else held
  still. One change is still one adjustment.
- A sweep on a car at a track is now worth driving for its own sake: it changes
  what the tool does, and not only what it says.
- The value a sweep found is trusted even when the time layer says nothing
  about that adjustment, which is the case the pressures are in
  (`ADR-0024`).
- A sweep of another car or another track is not used, and neither is one whose
  difference was inside its own scatter.
