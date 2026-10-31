# ADR-0055 — Sweep evidence feeds the envelope through full-setup rebuilds

## Context

`ADR-0054` built the envelope generator on optimization evidence: full setup
points the optimizer measured. A sweep is the denser evidence per
adjustment — several values with everything else held still — and the atlas
already kept each point's steady laps. Three things stood between a recorded
sweep and the certificate:

1. A sweep point could not be rebuilt into the setup that was in the car.
   The record held the swept value and the laps, but not the stored values
   of the swept key, its axle partner, or the rest of the base setup.
2. A sweep moves both corners of an axle together, so two of its setups
   differ in two parameters, and the generator's pair rule — one differing
   parameter — ignored every sweep pair.
3. The atlas never said who drove. An envelope is built for one named
   driver, and a record that cannot name its driver is evidence for no
   driver at all (`ADR-0053`).

## Decision

The sweep record now carries what the generator needs. `SweepRecord` gains
`base` — the full setup the sweep started from, in stored values — and
`driver`. Each `Swept` point gains `stored` — the stored values the car was
asked for, for the swept key and its axle partner, exactly as the game
received them. Records written before these fields existed read with them
empty and are skipped with a named reason, not guessed at.

`acautotune envelope` now merges two evidence sources. The optimization
evidence files are the first group; the sweeps this car and track hold in
the atlas are rebuilt into full measured setups and form the second, unless
`--no-sweeps` is given. Duplicate setups across the groups are resolved by
keeping the first group and naming every dropped duplicate.

The estimator's pair rule is relaxed to match. A pair's rise — the
lap-time difference inflated by both radii — is attributed to every axis
the two setups differ in, each at that axis's physical distance. This keeps
the one safety condition a Lipschitz bound has to meet,
`sum(s_i * d_i) >= rise` for every measured pair, with room to spare: the
whole rise on each differing axis sums to `|D| * rise` over the `|D|`
differing axes. It is deliberately conservative. Swept pairs — two corners
moved together — land their full rise on each corner's axis, so a parameter
whose only evidence is axle-coupled sweeps gets an upper bound, while a
parameter with single-parameter optimize evidence keeps its tighter slope.
Over-attribution weakens the certificate; under-attribution would break it,
and only one of those is a failure.

A rebuilt sweep point is evidence only when it can say what setup it was:
no `stored`, fewer steady laps than the telemetry gate asks, a driver that
is missing or not the one the envelope is for, or a setup outside this
run's search grid — each is left out with a note saying which and why.

## Consequences

- The envelope's evidence base widens from "what the optimizer happened to
  measure" to "every controlled experiment on record for this car, track
  and driver", which is the difference between a certificate built on a
  handful of points and one built on the sweeps that exist to measure laws.
- Old sweeps stay in the atlas and stay readable; they simply cannot feed a
  certificate, and the command says so per record.
- The relaxed attribution makes envelopes estimated from mixed evidence
  weaker than single-parameter estimates alone. That is the price of a
  bound that stays safe when a pair moved more than one thing, and the
  document carries the empirical caveat from `ADR-0054` unchanged.
- The stock-AI identity question is untouched: sweeps recorded from this
  machine name `project_reference_ai`, and a run under another driver
  skips them.
