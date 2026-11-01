# ADR-0057 — Pair rises are shared equally among differing axes, and coverage does not tighten a global certificate

## Context

`ADR-0055` attributed a measured pair's entire lap-time rise to *every*
axis the two setups differ in. That satisfied the bound's safety condition
(`sum(s_i * d_i) >= rise` per pair) with `|D| * rise` worth of reach, and
the tightness study built to research the method
(`scripts/check_certificate_tightness.py`) showed what that conservatism
costs: once a distant pair enters the evidence, every axis it touches is
inflated by the whole rise, and adding coverage *loosened* the certificate
instead of tightening it.

The study also surfaced a deeper property that no attribution rule can
fix. The synthetic law is quadratic; its slope grows with distance from
the optimum. One Lipschitz constant per axis must price the steepest
region of the grid everywhere, so measuring the far corners *raised* the
pressure constant from 0.158 to 0.319 s per psi and the global epsilon
with it. The smaller constant had passed the leave-one-out gate because
every measured point sat near the optimum, where the local slope is small:
the gate validates interpolation, and the out-of-sample promise of a
Lipschitz envelope (recorded as empirical in `ADR-0054`) is exactly what
stands untested where nothing was measured.

## Decision

The estimator now shares each pair's rise equally among its differing
axes: each axis is assigned the same absolute reach, `rise / |D|`, over
its own physical distance. Per pair the weighted reach sums to exactly the
rise, which is the least attribution that still pays for every measured
pair — anything smaller would break the one condition the bound must
meet. The leave-one-out refutation is unchanged and remains the empirical
backstop: an equal-shared estimate that still promises too much is caught
and refused like any other.

The study's structural finding is accepted, not patched: a single global
envelope is the honest floor — valid everywhere, tight nowhere far from
the measurements. Tightening is the job of region-wise bounds, one
constant per region of the grid, which is the branch-and-bound shape
`ADR-0053` already names as the bound provider's eventual form. That work
is the next slice of P7, informed by the measured numbers here.

## Consequences

- Certificates generated from mixed evidence (sweeps included) are less
  conservative than under full attribution; certificates from
  single-parameter evidence are unchanged, since those pairs differ in one
  axis and the share equals the rise.
- The desk studies now report the three findings explicitly: the greedy
  search saturates against its budget; coverage reveals steeper regions
  and loosens a global certificate while making it more honest; region-wise
  bounds are the path to tightness.
- The refutation gate's limit is documented where it belongs: it validates
  interpolation. Trust in extrapolation rests on the Lipschitz assumption,
  stated on the envelope document since `ADR-0054`, and on the ground-truth
  study checking the chain against a known law.
