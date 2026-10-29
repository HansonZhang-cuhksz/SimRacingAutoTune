# ADR-0046 — A sweep's yardstick is the laps, not the values it is comparing

- Status: accepted
- Date: 2026-10-29
- Decided by: two live sweeps that the old measure got wrong in opposite directions
- Relates to: ADR-0029, ADR-0040

## Context

A sweep says "this value was fastest, and the gap clears the scatter, so it is a
result". The scatter it used was the median absolute deviation of the *best laps
of the values it was comparing*.

That number is not an estimate of noise. It is an estimate of the values being
compared, so a real effect widens it and a coincidence narrows it, and both
happened on this machine within two hours.

**The coincidence.** Sixteen, seventeen and eighteen pounds over eight laps
each: 71.633 s, 71.637 s and 71.577 s. Sixteen and seventeen agreed to four
thousandths, so the median deviation collapsed to 0.004 s, the yardstick came
out at 0.006 s, and the sweep reported a 0.056 s gap as a result. It was
probably right about the direction and it had no business being that confident:
the same gap against tonight's lap times is not resolvable at all.

**The real effect.** Eighteen, nineteen and twenty pounds, the next sweep:
71.578 s, 71.700 s, 71.809 s. A clean order, 0.12 s between neighbours, and the
laps at each value repeated to three or four hundredths:

    18 psi   71.675 71.611 71.578 71.587 71.637 71.671 71.672
    19 psi   71.806 71.794 71.700 71.711 71.751 71.738 71.741
    20 psi   71.883 71.811 71.819 71.809 71.834 71.822 71.823

The median deviation across the three best laps was 0.109 s, the yardstick came
out at 0.162 s, and the sweep reported a 0.122 s gap as "not a result". The
yardstick was three times the spread of the laps it was meant to describe,
because the values were spread out -- which is the thing being measured.

So the measure was wrong in both directions, and the worse of the two is the
second: it hides real findings, and it hides them most when the effect is
largest.

## Decision

**The yardstick is the laps at the two values being compared.** A point carries
the lap times of its laps that are the car lapping -- the pace layer's own rule,
which already leaves out the lap out of the pits, a lap the car stopped on, and
the lap after one. The gap between the two best values has to clear twice the
sum of those two values' standard errors, which is the same yardstick
`pace.compare` has used for two rounds since ADR-0040.

**One implementation of it.** The project had three copies of the standard
error, in the pace layer, the behaviour verdict and the verification. They are
one function in `diagnosis/pace.py` now, and the sweep, the pace comparison and
both verdicts call it.

**The laps are recorded.** `Swept` carries `steady_laps`, so a recorded sweep is
judged by the laps it was measured on and a sweep read back from the atlas
cannot disagree with the sweep that wrote it.

## Consequences

- Tonight's sweep is a result, and the tool names eighteen pounds of front-left
  pressure as the fastest value it has measured: 0.122 s clear of nineteen
  against a yardstick of 0.061 s.
- Sixteen and seventeen are not resolved. 71.633 and 71.637 are a hundredth
  apart, and 71.637 against 71.578 is 0.059 s, which is inside the yardstick.
  The resolved statement is that eighteen is faster than nineteen and twenty.
- A sweep now needs laps at each value, not only a best lap, so a record written
  before this change has no yardstick and will not be judged a result. That is
  the honest reading of a record that did not keep them.
- What it costs: eight laps a value is close to the limit of what is worth
  measuring. The yardstick at eight laps is 0.06 s; a sixteen-lap stint would
  bring it to about 0.045 s and cost twice the wall clock. The sweep reports its
  own yardstick, so the reader can decide whether to spend that.
