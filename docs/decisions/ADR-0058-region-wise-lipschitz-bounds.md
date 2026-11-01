# ADR-0058 — Region-wise Lipschitz bounds, and where they do and do not pay

## Context

`ADR-0057` named the next slice: region-wise bounds, the branch-and-bound
shape, as the path to tight certificates. The single-region envelope must
price the steepest part of the law everywhere; the plan was to partition
the unmeasured grid and price each part at its own reach.

The tightness study then taught a harder lesson (recorded in its output
and the progress log): on a quadratic law, the steepest regions sit at the
grid's edges, coverage *raises* the global constant, and the certificate
loosens while becoming more honest. Building region-wise bounds had to
answer: does granularity actually buy tightness, or does the worst region
always touch the edges and price like the global region anyway?

## Decision

`regionwise_lipschitz_bounds` in `optimization/bounds.py` partitions each
axis's stored grid into maximal runs split at measured values and bounds
every unmeasured box of the product partition on its own: each measured
anchor offers `mean - radius - noise - weighted reach to the box's
corners`, the strongest offer wins, and the reach is exact because a
weighted distance to a box attains its maximum at a corner. The boxes
partition the whole grid, so candidate counts sum exactly to the
unmeasured count and `certify` checks completeness as before. When the
box count passes `max_regions` the provider falls back to the single
conservative region, which is sound everywhere and never tight.

The live optimize path uses the region-wise provider whenever a validated
envelope is in force: never looser (every box's per-anchor reach is at
most the global reach), strictly tighter wherever the binding gaps are
interior.

What the study and the tests established, stated plainly:

- Strict tightening is real but geometric: the unit grid's interior runs
  near a strong anchor beat the global endpoint-reach bound clearly. The
  certified epsilon falls where the binding uncertainty is interior.
- It is not universal: on the quadratic study law the binding unmeasured
  neighbourhood touches the grid's edges at every coverage level, and
  region-wise bounds track the global bound exactly there. Both findings
  are kept in the record; the study prints which one the current evidence
  gets.
- Tightness lives where the law is steepest. Bounds granularity decides
  who prices a region; only measuring that region makes it cheap.

## Consequences

- Certified runs can only get tighter or stay equal; no driver pays
  anything for the improvement.
- The single-region envelope remains as the documented floor and as the
  capped fallback, so the provider is sound on grids too large to box.
- The refutation gate, the envelope generator, and the equal-share
  attribution are untouched: region-wise bounds consume the same
  validated document.
- The desk studies gained their third probe: the tightness script now
  reports global against region-wise epsilon per coverage level, so a
  future change that breaks the "never looser" property fails in the
  open.
