# ADR-0014 — The damper symptom has no detector

- Status: accepted
- Date: 2026-10-28
- Decided by: the shape of the evidence

## Context

The rule book is keyed on a symptom class, and the conversation layer can only
answer with a class the rule book declares. A driver who says the front is harsh
over the kerbs, or that the car kicks on a bump, or that the suspension packs up
and the wheel stops following the road, is describing a damper. There was no class
for that description.

`diagnosis/classify.py` decides the classes from measurements. For the damper
there is nothing in the trace to judge a histogram against. A car that spends four
fifths of its measured samples in its slow rebound band may be exactly right for
that car and that circuit: the band a lap falls into is a description of the input
the road gave, and not by itself a fault. To turn the histogram into a symptom the
tool would need a reference for what the histogram should look like, and the only
reference available would be a number this tool wrote down.

That is what requirement R6 and R11 are there to prevent: advice that cannot be
wrong cannot be right, and a rule written for one car is wrong for the next.

## Decision

The rule book's vocabulary gains `damper`, and there is no detector for it.

The rule is reached from the driver's words. The rule carries the words a driver
uses — harsh, kick, kerb, bounces, packs up, unsettled — and the playbook ranks a
rule whose words the driver actually said above one that does not name them. The
histogram is what checks the change afterwards: the signature says the front's
fast-bump share rises and the bottoming events rise, and the falsifier is the
histogram showing that the rate never reached the boundary this car declares.

The ordering gate puts the rule at position four: pressures, then springs and ride
height, then alignment, then dampers.

## Consequences

- A session measured without the car's declaration cannot answer this rule,
  because the bands its signature measures are the car's own.
- A driver who describes harshness, and whose trace never reaches the boundary the
  car declares, is told that the fast branch cannot be the cause. That is the
  falsifier working, and it is the answer the rule gives in its own words.
- The change is one adjustment, as the rules require: `DAMP_FAST_BUMP_LF`, softer,
  by one, and the histogram is read again after the next stint to see whether the
  share moved.
- A detector becomes possible when a reference exists — a car's own damper map, or
  two sessions of the same car with one adjustment changed — and this decision is
  where the reference would be recorded when it is established.
- The class is in the intake's vocabulary, so the conversation layer can hold the
  complaint. The rule book holds one damper rule; the class is where the next one
  would sit.
