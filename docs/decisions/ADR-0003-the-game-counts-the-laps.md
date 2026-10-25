# ADR-0003 — The game's lap counter decides which laps count

- Status: accepted
- Date: 2026-10-25
- Decided by: implementation, on evidence from a real session

## Context

The first feature layer found laps by watching the spline position wrap from one back to zero, and timed them from the telemetry. It dropped the lap the log began in the middle of and kept everything after it.

The second real session showed that this is not enough. The log holds 26 wraps of the spline position. Two of them are not laps:

- the first, 121 s long, is the run from the pits to the line at the start of the session;
- the seventh, 43 s long, is the run from the pits back to the line after the car had been put back to the pits at 27.8 % of the lap, at which point the game reset its own lap counter to zero.

Both were being counted as laps. The 43 s one was the fastest in the session, so the feature layer reported a best lap of 43 s on a circuit where the car was doing 73 s.

The game publishes the information needed to tell the two apart: a lap counter, the time of the last completed lap, the best lap so far, and a flag for a lap the game has invalidated. The feature layer was reading none of it.

Reading the log at sample level shows exactly how the game behaves at the line:

| sample at the crossing | spline position | lap counter | elapsed this lap | last lap |
|---|---|---|---|---|
| −1 | 1.0000 | 2 | 73068 ms | 73276 ms |
| 0 | 0.0006 | 2 | 73092 ms | 73276 ms |
| +1 | 0.0012 | 3 | 18 ms | **73103 ms** |
| +2 | 0.0017 | 3 | 42 ms | 73103 ms |

The crossing itself is the first sample with a small spline position. On that sample the counter has not moved and the elapsed time is still the lap that just ended. The game commits the lap one or two samples later, and the official time of the lap appears then. Reading the time at the crossing gives the lap before, which is how the 43 s lap looked like a lap at all.

## Decision

The spline position finds the crossings; the game decides what they mean.

- A lap counts when the game's lap counter increments across the crossing. A crossing the game did not count is not a lap, and neither is the run from the pits that follows it.
- The time of a lap is the game's own `last_lap_ms`, read on the tick where the game commits it. The time measured from the telemetry is kept beside it, and the two agree to within one sample.
- A lap the game flagged as invalidated is not counted.
- The search for the commit tick stops at the next crossing, because a commit that lands after it belongs to the next lap.

The invalidation flag is read across the lap's own rows and the boundary row is left out, because the tick on which the game commits a lap still carries the verdict of the lap before it. Which way the game clears the flag could not be observed, because no lap in any session so far was invalidated.

## Consequences

- `select_laps` can be given a time limit and the answer is the number of laps a driver would count: the game counted them, the game did not invalidate them, and they are inside the limit.
- The best lap and the pace variation are measured over the counted laps. The pace variation in particular has to be measured over all of them and not only the quick ones, because the spread is the inconsistency being measured.
- The bridge writes the counter, the last lap time, the best lap and the invalidation flag, so this depends on the bridge being the version that reads them.

## Alternatives considered

- Count every spline wrap and drop the ones that look wrong: rejected, "looks wrong" is a judgement the game has already made.
- Use the timing screen's numbers by scraping the game's own session files: rejected, a practice session writes none, and the game already publishes the counter to the app.
- Treat the telemetry-measured time as the lap time: rejected, it is accurate to one sample and it is not the number on the timing screen.
