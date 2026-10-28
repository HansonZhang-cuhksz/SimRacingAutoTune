# ADR-0025 — A change that cost more than the driving could have made it is taken back out

- Status: accepted
- Date: 2026-10-28
- Decided by: the search the loop is meant to run, read against `ADR-0018` and
  `ADR-0021`

## Context

`ADR-0021` stops the search offering a direction again after it cost time. It
says nothing about the car, which keeps the change. That is enough to stop the
search repeating a mistake and not enough to keep it from building on one: the
next round diagnoses the car as it now is, which is a car worse than the one
before it, and plans its change on top of the loss. A search that walks away
from the optimum it was asked to find is not a search.

`ADR-0018` says the driver is left with the fastest setup that was measured. A
change that is left fitted after it cost time is a setup that was measured and
found slower than the one before it, still in the car while the next measurement
is taken.

Two routes carry a change to the car: the setup file the game keeps, and a
request to the app in the running session (`ADR-0011`, `ADR-0016`). A revert
that reached one of them would leave the car and the file saying different
things, which is the failure the two routes exist to avoid.

An instruction is a contract with the driver, and there is only ever one
(`R12`). The instruction that asked for the change goes on asking for it after
the change has been undone, unless it is taken back.

## Decision

A loss bigger than the driving could have made it takes the change back out
before the next round is planned.

The limit is the one the refusal already uses (`LOSS_LIMIT` in
`diagnosis/playbook.py`): twice the scatter of a single round, because the
difference of two rounds carries the scatter of both. The revert and the refusal
are the same question asked at two moments, so they read the factor from one
place and not from two.

- Both corners of the axle come back when the rule moved both, because that
  pair is one prescription and undoing half of it leaves the car asymmetric.
- The revert goes by both routes, the file and the app, and it is asked of the
  app as request zero, because a revert is not a prescription.
- The instruction that asked for the change is retracted, and the one that was
  removed is named to the driver.
- A fitted setup that cannot be read leaves the change where it is, and says so.
  Nothing is undone on the strength of a file that could not be read.
- A loss inside the limit is the driving. A change is not undone on the strength
  of the driving.

## Consequences

- The car the next round diagnoses is the car the round before it measured, plus
  one change that held.
- A direction the atlas would still offer again cannot have been undone by the
  loop, because the two decisions cannot disagree.
- The driver is told that the change came back out and why, with the two numbers
  that decided it, rather than finding a setup file that differs from the one
  they last loaded.
- There is no standing instruction after a revert. A new prescription replaces
  it at the next round, and a check made in between says there is none rather
  than checking against a contract that was withdrawn.
- Measured against the atlas, a reverted round is still a record: the response
  stays, with its verdict and its cost, so the direction is still refused.
