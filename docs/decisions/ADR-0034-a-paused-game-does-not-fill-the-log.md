# ADR-0034 — A paused game does not fill the log with the same frame

- Status: accepted
- Date: 2026-10-29
- Decided by: a defect measured in a real log
- Relates to: ADR-0019, ADR-0033

## Context

The session the owner started, read for what else it could say, is mostly
nothing. From 42 seconds to 355 seconds every channel is identical to the
sample before it: speed 106.6 km/h, spline position 0.023, gear 3, for sixteen
samples twenty seconds apart. The game was paused, and it went on answering
with the frame it last had. The bridge asked forty-eight times a second and
wrote the answer every time.

Measured over the whole file: **16621 of 21425 rows are the row before them,
77.6 per cent, in one run of 16551 rows** -- 313 seconds of a session that
lasted 447.

Three numbers taken from that session were wrong because of it.

The damper histogram says `slow bump 40 per cent, slow rebound 49 per cent`
over 3730 samples and `17672 samples the channel cannot resolve`. The channel
cannot resolve them because the suspension is not moving; a share over those
samples is a share over a stationary car counted four times.

The lap the game counted is 99.019 seconds. The trace's own span between two
wraps of the spline is 419.5 seconds, because the pause sits inside it. The
tool keeps the game's figure, so the loop is not misled -- but a reader who
sees both numbers cannot tell which to believe.

And the log's own length, 447 seconds, is presented as the length of the
session, as though the car had been driving for seven and a half minutes.

## Decision

The bridge does not write a frame the game has already handed over, and the
tool says how much of an older log is one.

**In the bridge.** A frame whose channels are all identical to the frame before
it is counted and not written. The next frame that carries new state keeps its
own time, so the gap stays visible in the log rather than being smoothed away.
The count is written into the sidecar as `repeated_rows`, so the record says
what was passed over. Nothing is remembered across logs, so a session always
writes its first frame.

**In the tool.** The same comparison is made when a log is read, because logs
written by 0.7.0 and earlier are already on disk. `analyse` and `diagnose` say
the share in plain words when it is above ten per cent, and say that the lap
times are the game's own and are not affected.

**The rate comes from the sidecar.** A log that now has gaps in it cannot be
measured for a rate by dividing its row count by its duration: the samples sit
further apart than the session's own rate. The sidecar already records
`sample_hz`, and that figure is used when it is there.

The bridge is 0.8.0 and `dist/ac-telemetry-0.8.0.zip` carries both this change
and the name fix of ADR-0033.

## Consequences

- A session's samples are frames in which something happened. Shares over them
  are shares over the session, not over the session plus the time it was
  paused.
- A log stops claiming a duration the car did not drive. The gap is visible:
  the time between two rows can be longer than one sample interval.
- A reader of an older log is told, before the numbers, that most of that log
  is one frame. The numbers are not silently corrected, because the rows are
  the record and the record is not rewritten.
- What this does not fix: the share of an older log is still four parts
  nothing, and the histograms computed from it are still diluted. Only a
  session driven with 0.8.0 in the game is clean. This is said, not hidden.
- What is still unknown: why the game was paused for 313 seconds of a session
  the owner had just started. The likely cause is that the window lost the
  foreground, which is now the very thing the program arranges before pressing
  Enter -- so a stint the program starts itself should not hit it, and a log
  from such a stint is the measurement that will confirm it.
