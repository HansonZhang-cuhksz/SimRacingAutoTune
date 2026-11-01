# ADR-0062 — A run names its search domain

## Context

Preparing the first live run on the real car found two facts that the
research had not confronted, because the study law had four parameters and
a real car has fifty.

`SearchSpace.from_car` built axes for every parameter the car declares, and
refused the whole car when any one stored value fell outside its
declaration. The BMW Z4 GT3's fitted setup has twelve such values: four
cambers stored in tenths of a degree (`CAMBER_LF = -27` against a declared
−5…−0.5), and eight damper values that are click indices larger than the
declaration's own `(MAX - MIN) / STEP` allows (`DAMP_FAST_REBOUND_LF = 38`
against a click count of 13). The engine limiter holds its physical value
where its declaration says click index — that one is legal as a physical
value, which is a different case. These are the stored-unit anomalies
recorded in `ADR-0005` and left open as PLAN question Q5.

Even for the thirty-eight parameters that read cleanly, a domain of that
size answers no question a driver can use: a certificate over fifty
parameters needs a measured pair differing in every one of them, which no
evening of stints produces.

## Decision

`SearchSpace.from_car` takes `keys`, the search domain: the declared
parameters a run may move. The `optimize` command exposes it as
`--parameters`, and `envelope` takes the same names so an envelope is built
over the domain it will be applied to.

A parameter the car does not declare is refused by name, an empty domain is
refused, and the hard tuning order still decides the axis order whatever
order the names arrive in. A parameter outside the domain is not required
in the fitted setup, which is what lets the pressures be searched on a car
whose stored camber cannot be read.

The certificate records the domain as an assumption: either "every
parameter the car declares", or the count and the names, followed by "the
others were not searched". A claim about four adjustments never reads as a
claim about the car.

## Consequences

- The Z4 GT3's first pressure domain builds: four axes, 1 336 336 candidate
  setups, every stored value legal. That is a space no exhaustive search
  touches and a certificate can cover, which is the shape P7 was written
  for.
- Choosing the domain is now an engineering decision with a recorded
  consequence, which is correct: a race engineer does not search fifty
  parameters at once, they work a stage at a time in the order R4 fixes.
- The unit anomalies remain open and are not papered over. A camber or a
  fast damper is simply outside the domain until the game's own answer
  settles their stored unit (Q5, `ADR-0005`). The tool refuses rather than
  guessing, which is R2.
- `--parameters` is required for any real car to certify anything. The live
  run's first command names the four pressures.
