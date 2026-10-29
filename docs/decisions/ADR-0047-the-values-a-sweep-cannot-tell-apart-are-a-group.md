# ADR-0047 — The values a sweep cannot tell apart are reported as a group

- Status: accepted
- Date: 2026-10-29
- Decided by: two sweeps of the same adjustment on the same evening
- Relates to: ADR-0046, ADR-0029

## Context

Two sweeps of front-left pressure were driven on the same evening, eight laps a
value, and they disagreed about which value was best by a hundredth of a second:

    the first sweep    16 :: 71.633   17 :: 71.637   18 :: 71.577
    the second sweep   17 :: 71.595   18 :: 71.578   19 :: 71.700

Eighteen won both. Seventeen was 0.059 s behind it in the first and 0.017 s
ahead of the other way round in the second: the same two values swapped places
within a hundredth, which is the order of the sweep's own noise on this car.

A verdict with two answers -- "a result" or "not a result" -- has nothing to say
about that. It either picks eighteen and implies seventeen is worse, which the
data does not support, or it refuses everything, which hides the one thing the
data does support: that both are clear of nineteen.

## Decision

**The fastest value is put with every value it cannot be told apart from.** Two
values are the same car when the gap between them is inside the yardstick from
ADR-0046 for that pair. The set of them is what the sweep offers.

**The sweep has found something when that group is clear of the best value
outside it.** The gap that has to clear the yardstick is from the group's best
to the next value down, so a sweep whose group takes every value it drove has
found nothing, and says so.

**The group is named.** The sentence names every value in it and says the values
cannot be told apart at this many laps, so a driver reads "eighteen and
seventeen, and both are clear of nineteen" rather than a coin toss presented as
a measurement.

## Consequences

- Tonight's second sweep reads: `PRESSURE_LF = 18 and 17 was the fastest at
  71.578 s, 0.122 s clear of 19, which is more than the driving alone is worth
  (0.062 s). Those values cannot be told apart at this many laps`.
- The change a driver is handed is still one value -- the fastest of the group --
  because a setup file holds one number. What changes is that the tool no longer
  claims the other value is worse.
- A sweep that ties all the way down finds nothing, which is the same answer it
  gave before for that data.
- What it costs: the group is built by walking the values in order of their best
  lap and stopping at the first value outside the yardstick. Values are not
  transitive -- three values a hundredth apart, where the outer two are two
  hundredths apart, is a group of three; the walk handles that, and it also
  means a value in the middle of a gap is charged to the group rather than to
  the value below it. That is the conservative direction for a claim of "best".
