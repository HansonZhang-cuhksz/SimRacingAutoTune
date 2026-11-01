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
2. At least one whole power of ten brings **every** one of them inside the
   declared range.
3. Where more than one does, the **smallest correction** is taken — the
   factor nearest one.

The third test was not in the first draft, and the Z4 GT3's rear camber is
why. `CAMBER_LR = -13` against a declaration of `-3..0.5` is inside that
range after dividing by ten, by a hundred *or* by a thousand, because the
range spans zero; a rule that demands exactly one factor refuses a car whose
unit is not actually in doubt. Requiring one factor to reconcile the whole
family does not rescue it either, because the front cambers carry the same
ambiguity. So the tie-break is stated instead of implied: a file out by a
thousand when ten explains it is not an explanation worth having.

Two further facts the real car settled, which the design did not foresee:

- **The declared step does not divide the file's values.** A camber declared
  in whole degrees steps `-50, -40, -50...` tenths and never lands on `-27`.
  A parameter adopted through a scale is therefore searched at the file's own
  granularity — one unit — which is the finest change the file can express.
- **The family is the evidence, not the single value.** `CAMBER_LR = -13`
  alone is ambiguous; the four cambers together are not, and the derivation
  is asked for the family's values.

A scale that passes those tests is recorded on the axis of the search space,
with the values it was derived from available to the report, so a run can
print where its units came from. Read and write both go through it, and the
conversion is done in decimal rather than binary floating point, because the
float round trip is not exact: measured here, `-48 * 0.1` divided back gives
`-48.00000000000001`, and that written into a file is a different value to
the game.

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
