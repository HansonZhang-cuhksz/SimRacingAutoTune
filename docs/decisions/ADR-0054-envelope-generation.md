# ADR-0054 — The sensitivity envelope is generated from measured evidence

## Context

ADR-0053 made the global certificate conditional on a validated sensitivity
envelope, and `optimization/bounds.py` consumes one as an external document:
`validated: true`, the matching car, track and driver, and one non-negative
sensitivity per declared parameter. Nothing in the project produced such a
document. The certificate path was a reader without a writer, so the
`certified_epsilon_optimal` outcome was unreachable in practice and every run
reported `best_measured`.

Two failures had to be designed out of any generator.

1. **Noise reading as physics.** A measured slope between two setups is the
   true slope plus noise on both laps. A Lipschitz constant estimated from
   the raw slope can fall short of the true one, and the certificate would
   then promise laps the car can actually beat.
2. **Self-masking outliers.** If the sensitivities used for validation are
   estimated from all the data, one extreme point raises the sensitivities
   with its own deviation and is then cleared by the bound that deviation
   bought. A leave-one-out check that reuses the global estimate certifies
   nothing.

## Decision

`optimization/envelope.py` generates the envelope from the measurements an
`optimize` run already recorded, in three steps.

1. **Estimate.** For each parameter, take every measured pair of setups that
   differs in that parameter alone. The sensitivity is the largest pair
   slope — the absolute lap-time difference inflated by both confidence
   radii, over the physical distance between the two stored values, in the
   car's physical units via its own `MIN + index * STEP` declaration. The
   radii are added because the constant must cover the true slope and the
   measured difference can fall short of it by the noise on both points. A
   parameter with no measured pair gets no invented sensitivity: the
   estimate refuses, and the run is told which parameter lacks evidence.
2. **Refute.** Every measurement is held out in turn. The sensitivities are
   re-estimated from the anchors it left behind — never from the full set —
   and the strongest lower bound those anchors give the held-out point is
   compared with the fastest lap time its own measurement still allows. A
   bound above that refutes the envelope, and no document is written.
   Evidence too sparse to estimate a sensitivity around a held-out point is
   a refusal, not a skipped check: the envelope cannot call itself validated
   against a setup it never checked.
3. **Ship.** The document carries the all-data estimate. A maximum over all
   pairs is at least the maximum over any subset, so the shipped
   sensitivities are no smaller than the ones every held-out check ran with,
   and the certificate receives a more conservative envelope than the one
   that survived, never a bolder one.

The document records the noise allowance it was validated with. The loader
in `bounds.py` now refuses a run whose `--bound-noise` is smaller: a run
that subtracts less noise than the validation allowed makes stronger
promises than were checked.

The command is `acautotune envelope --car ... --track ...`. It reads the
run's evidence JSON (or files named with `--evidence`), checks the car,
track and driver identity on every file, and writes
`var/envelopes/<car>__<track>.json` for `optimize --sensitivity-file` to
consume. A `--margin` above 1 scales the estimates up; below 1 is refused.

The validation is empirical and the document says so: it proves the
envelope consistent with everything measured, under a Lipschitz assumption,
not a property of the untested setups. That is exactly the strength
ADR-0053 assigned to a validated envelope, and no more.

## Consequences

- `certified_epsilon_optimal` is reachable end to end inside the project:
  measured evidence in, envelope out, certificate up.
- Sparse evidence fails fast at generation time with the parameter named,
  instead of failing silently inside a certificate.
- An outlier lap cannot validate itself; it either refutes the envelope or
  is absorbed into a larger, still-conservative shipped sensitivity.
- The stock-Assetto-Corsa-AI identity question from ADR-0053 is unchanged:
  an envelope generated from `project_reference_ai` evidence names that
  driver, and a run under a different driver refuses it.
- The generator reads optimization evidence only. Sweep results are not yet
  persisted in a form it can read; that is the next widening of the
  evidence base.
