# ADR-0059 — The leftover budget is spent on coverage, through the ordered path

## Context

`ADR-0057`'s tightness study measured a defect in the search itself: the
staged loop stops when improvements dry up, so a budget raised past that
point went unspent — thirteen setups measured whether the budget was 13 or
220. A stake is not a plan. The same study showed what the certificate
actually needs: the far, unmeasured grid priced, which is coverage, not
more attempts near an incumbent the car has already found.

## Decision

`StructuredOptimizer` gains `explore_unmeasured`. When the staged loop
finishes with budget left, the search spends it on coverage:

1. pick an unmeasured setup as far as possible from everything measured;
2. reach it through `transitions_from(current, target)` — one legal change
   at a time in the hard tuning order, so a far corner is still approached
   the way a mechanic would approach it;
3. measure each step, count the intermediate points as measurements of
   their own, and pick the next farthest target from the enlarged set.

The target choice is a separable heuristic, not a search of the grid: each
axis's stored values are ranked by distance to the nearest measured value
on that axis, and combinations of the top-ranked values are walked, bounded
at 4096 candidates. Ranks are lower bounds on the true distance to the
nearest measured setup, and they are maximised at the axis endpoints — the
corners. When even the corners are measured the remaining gaps are
combinations of measured values, invisible to any per-axis score, which is
why the fallback enumerates combinations rather than axis values alone.
The grid itself is never materialised; a real car's grid is far too large.

`restore` now walks the ordered path too. A path cut short by the budget
leaves the car mid-route, and a direct jump back would be a multi-parameter
change — the discipline this module exists to keep.

The live `optimize` path enables exploration only when a bound provider is
in force — with a validated envelope, coverage is what the certificate
prices; without one the run is a best-measured search, and extra stints buy
nothing it can claim.

## Consequences

- The measured effect on the study's law: budget 48 measures 48 setups
  instead of 13, and budget 220 measures 220 instead of 13.
- The certificate does not thereby become tight on that law — the four
  findings stand, and coverage still reveals the steep regions that a
  global Lipschitz constant must honour. What changed is that the budget
  now buys evidence rather than idling, and probes 2 and 3 report exactly
  what that evidence is worth.
- Every intermediate setup on an exploration path is a measurement in its
  own right, so a path to a far corner also fills the grid near it, which
  is the shape the region-wise provider prices best.
- A live run without an envelope behaves exactly as before: no extra
  driving, no new claim.
