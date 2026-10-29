# ADR-0051 — A change that was never in the car is not recorded

- Status: accepted
- Date: 2026-10-30
- Decided by: two atlas records that measured nothing
- Relates to: ADR-0050, ADR-0043

## Context

The check of a prescribed change asks whether the change was in the car for
the session being judged. The game records the setup it ran and the log does
not, so the check reads that record.

It used to read it from the file the game keeps, which is written when the
session ends. A session that is still running is not in that file yet, and the
check could not tell whether the change had reached the car.

Not being able to tell was treated as being able to tell. The check measured
the session, wrote down a verdict, and put the record in the atlas. Two such
records were written on the night of 30 October, both for `TOE_OUT_LF 5 -> 4`,
both for sessions that ran the toe at five.

An atlas record is read as evidence: it is what the refusal reads to decide
that a change has already been tried, and it is what the priors are built
from. A record of a change the car never ran is not evidence about the change,
and one of those two records refused the rule's own next step.

## Decision

**A session whose setup is not known says that it says nothing, and nothing is
recorded.** The check returns the reason and no record.

**A session that ran a different value is the same.** That was already the
rule, and it is now reachable: the app publishes the setup the car is running,
so the check can tell what the session ran even while the session runs
(ADR-0048).

**The two records that measured nothing are out of the atlas.** The atlas is
append-only for evidence, and these were not evidence. They were removed by
name, with the reason written down.

## Consequences

- The atlas holds measurements, and every refusal in it is a refusal based on
  something that happened to a car.
- A session that says nothing is reported as saying nothing, which is what the
  driver needs to hear: the change was not judged, rather than judged and found
  unclear.
- What it costs: a change whose setup cannot be established is not recorded,
  so the next prescription does not know about it. That is the honest state of
  it -- the tool does not know whether the change was tried, and saying so is
  better than a record of a car that never had it.
