# ADR-0064 — A stored unit is derived from the car's own files, in whole powers of ten

## Context

`ADR-0005` found that some stored setup values do not match the unit their
own `setup.ini` declares, and left the rule for deriving the real one open
(PLAN Q5). The survey recorded in the progress log turned that from one
car's oddity into a property of the files: across the five cars on this
machine there are 176 out-of-declaration values in every damper family,
in camber, and in the engine limiter. So the declaration does not describe
what the game writes for those families, and a tool that believes it will
either refuse the car or write nonsense into it.

Three cases, and they are not one problem:

| family | what the file holds | what settles it |
|---|---|---|
| camber | tenths of a degree (`-27` for −2.7°) | the range, uniquely, in every car; and the car's measured static camber |
| engine limiter | a physical value where the declaration says click index | the value is legal in one of the two representations |
| fast and slow dampers | small integers (`38`, `22`, `13`) against ranges in the thousands | nothing in the files; only the game's own readback |

`ADR-0023` already derives one unit this way for ride height: the ratio of
the rod length the car declares to the value its setup holds, accepted only
when at least two corners agree on a whole power of ten. This generalises
that rule to any parameter, and refuses where it cannot be applied.

## Decision

A parameter gains an optional **stored scale**: the factor that converts
the value in the file to the value the declaration describes. It is
derived, never listed, and only where the evidence is unambiguous:

1. The stored values of the parameter, gathered from the car's own saved
   setups, are all outside the declared range.
2. Exactly one whole power of ten — `10`, `100`, `1000`, or `0.1`, `0.01`,
   `0.001` — brings **every** one of them inside the declared range.
3. More than one power would work, or none would: no scale is adopted and
   the parameter is refused as before.

A scale that passes those three tests is recorded on the car model with the
values it was derived from, so a run can print where its units came from.
Read and write both go through it: a value read from the file is divided by
the scale before it is validated or used in a bound, and a value written is
multiplied by it, in the stored representation the file holds.

The engine limiter is a separate case and is not a scale: a value that is
legal as its declared representation is taken as declared, and a value
legal only as the other one is taken as the other, with the parameter
refused when both or neither reading is legal.

The dampers get no rule. No power of ten brings them inside their
declarations, so nothing is derived and they stay outside any search
domain. What settles them is the in-game readback, which is a measurement
rather than a rule, and it is recorded as a decision of its own when a live
session produces it — not pre-empted here.

## Consequences

- Camber becomes searchable on every car on this machine, because ten
  divides it into range everywhere; that is one of the adjustments the
  ordering rule puts before the dampers and aerodynamics, so the domain a
  run can work through widens in the right place.
- Nothing is guessed: a parameter that fails the uniqueness test behaves
  exactly as it does today, which is to be refused.
- The rule is stated in the car's own terms, so it travels to cars this
  machine does not have. No parameter name appears in it, which R11
  requires.
- Writing through the scale is the risky half and is why this is a decision
  before it is code: a scale that is wrong by a factor of ten writes a
  camber that ruins a set of tyres, and the check that it is wrong is a
  car that behaves oddly rather than an error message. The implementation
  follows with the tests that compare a round trip against the five setups
  on disk, and no writing path is enabled until that round trip is exact.
