# ADR-0066 — The search is judged by what the car did, not only by the clock

## Context

The tool grew two tracks that did not meet. `diagnosis` reads the car — the
balance in each part of a corner, the ride, the thermal state, the braking —
matches what it finds against a rule book of mechanical causes, and names the
change to make with a signature that says what should move and which way.
`optimization` searched the setup space and judged every experiment by lap
time alone: a proposal was ranked by what it was predicted to be worth, and a
change was kept when the mean lap came down.

The owner put the objection plainly: the program should tune the car from its
dynamics, not from lap times. He was right about the consequence. A lap is
one number produced by a car, a driver, and a track that is rubbering in. Two
setups can differ by a tenth that is the driver's mood; a setup that improves
the car and a setup that only looks quicker are not distinguishable by the
clock alone, and the search had no other instrument.

## Decision

The search keeps the clock as its scoreboard and stops letting it be the only
voice. Three things change.

**It is steered.** After every stint the session is measured exactly as
`diagnose` measures it, the rule book is asked what the car is doing, and the
change it names is what the next proposal is weighed against. That is
`DiagnosisGuidedPredictor`: the indicated change is given extra optimism, so
it ranks first among otherwise equal candidates. Only the order changes — the
predicted lap time is never touched, so the numbers a certificate is built
from stay the numbers that were measured.

**It is judged.** The rule states which measures will move and which way.
`verify` checks that prediction against the session that followed. A change
whose predicted measure moved the *wrong* way is refused however fast the lap
was, because a quicker lap with worse behaviour is the driver or the
conditions rather than the setup. A change whose measures moved as predicted
is kept even when the stopwatch has not caught up. When the measures cannot
tell — too few laps, or scatter wider than the movement — the lap time
decides, as it always did.

**It hands over the behavioural preference.** The setup written for the
driver is the one the run's judgements preferred, not the one with the
smallest mean. The certificate stays on the lap-time incumbent, because it is
a statement about lap time and a bound over untested setups; the two are
reported separately so they can never contradict each other. One says what to
drive, the other says what the evidence supports.

## Consequences

- A change that the rule said would reduce entry understeer and did not is
  taken out of the car even if it was quicker, and the tool prints the rule's
  own reason rather than a bare "worse".
- A change that did what the rule said stays in the car even if the lap time
  has not yet reflected it, which is the case that most matters early in a
  session when the track is still rubbering in.
- Where the diagnosis cannot be made — fewer than four counted laps, pace that
  does not vary, a track with no named corners, or an adjustment outside the
  search domain — the run says so and falls back to lap time rather than
  pretending to reason it did not do.
- The rule book now has two consumers, the conversation and the search, and
  they read it the same way; a prescription the mechanic would give and a
  stint the search runs can no longer disagree about what the car needs.
- What this does not yet do: the `sweep` command still measures a law by lap
  time, which is right for a law, and the fast dampers are still outside the
  domain until their stored unit is settled (`PLAN.md` Q5).
