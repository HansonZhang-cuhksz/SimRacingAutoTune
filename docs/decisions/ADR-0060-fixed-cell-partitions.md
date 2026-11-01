# ADR-0060 — Fixed cell partitions, and the tightest sound partition wins

## Context

`ADR-0058` partitioned the grid at the measured values and bounded each
box. The tightness study then showed the partition collapsing: coverage
spreading (`ADR-0059`) measures every axis value early — the per-axis
distance ranking picks endpoints, and the ordered path measures the values
between them — so no axis has an unmeasured value left, the run partition
becomes one box, and region-wise bounds track the global bound exactly.
The provider was sound and useless for the shape the search actually
produces.

## Decision

`regionwise_lipschitz_bounds` gains a `cells` argument: split every axis
into a fixed number of contiguous groups whatever was measured, and bound
each box of the product grid on its own. The existing partition stays as
the default, since it is the better one when the search left clustered
measurements either side of an unmeasured axis value.

Because a certificate's epsilon is set by its *weakest* region, and every
candidate partition is sound, the choice between them is made by
measurement rather than by assumption: `tightest_region_bounds` computes
the run partition and the two- and three-deep cell partitions and returns
the one whose weakest region promises the most.

The live `optimize` path and `certifiable_epsilon` both use
`tightest_region_bounds`, so the epsilon the envelope command reports is
the epsilon a run holding that envelope would actually certify.

## Consequences

Measured on the study law (256 setups, spread 1.130 s), certified epsilon:

| measured | run partition | tightest | note |
|---|---|---|---|
| 13 | 2.524 s | 1.696 s | cells win |
| 21 | 3.061 s | 1.446 s | cells win |
| 37 | 3.061 s | 0.950 s | cells win |
| 109 | 3.173 s | 0.913 s | cells win |
| 189 | 3.182 s | 0.791 s | cells win |
| 220 | 3.204 s | 0.620 s | inside the grid's whole spread |

- The cells partition wins at every evidence level measured, and by a wide
  margin once coverage exists: at 220 of 256 setups the certified epsilon is
  0.620 s against a grid whose entire spread is 1.130 s. A near-optimality
  claim inside half the grid's own range, earned on 86 % of the setups
  rather than all of them, is the requirement P7 exists to meet.
- The earlier global-only number was never wrong, only blind: one constant
  per axis must honour the steepest neighbourhood, and cells let each
  neighbourhood be priced where it sits.
- Cost is bounded as before — box count is checked against `max_regions`
  and falls back to the single global region — and the candidate search is
  three partition computations, not a search of the grid.
- The refutation gate and the envelope document are unchanged: partitions
  consume the same validated sensitivities.
