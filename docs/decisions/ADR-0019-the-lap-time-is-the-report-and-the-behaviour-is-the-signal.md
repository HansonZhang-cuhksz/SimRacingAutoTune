# ADR-0019 — The lap time is the report, and the car's behaviour is the signal

- Status: accepted
- Date: 2026-10-28
- Decided by: the sessions of 25 to 27 October 2026, read off the logs on disk

## Context

The search has one objective: the fastest setup. The rule book ranks the
changes by what a mechanic knows will help, and the verification checks that
the mechanism held. The lap time says whether the car got faster.

The six sessions on disk for the Z4 GT3 at Magione say how much the lap time
can carry:

| session | laps | best | median | mean | error of the mean |
|---|---|---|---|---|---|
| 25 Oct 14:59 | 24 | 72.015 | 73.378 | 76.232 | 1.477 |
| 25 Oct 15:42 | 21 | 72.656 | 73.780 | 76.101 | 1.058 |
| 26 Oct 18:07 | 11 | 71.990 | 72.928 | 74.028 | 1.194 |
| 26 Oct 18:42 | 14 | 71.980 | 73.087 | 76.397 | 1.991 |
| 27 Oct 12:42 | 18 | 71.899 | 72.880 | 73.938 | 0.912 |
| 27 Oct 21:44 | 17 | 71.532 | 73.221 | 75.387 | 1.191 |

The changes the atlas records moved the understeer ratio at every step:
1.210, 1.175, 1.137, 1.130. The lap time over the same steps moved
+0.641, -0.666, -0.010 and -0.081 seconds.

So the two agree, and they do not agree equally well. The understeer ratio
separates the setups at every step, by 0.005 to 0.073. The lap time
separates them only when the change was worth about half a second, and the
two changes that moved the measures most are the two that moved the lap time
most. The mean lap time separates nothing at all: the error of the mean is
one to two seconds, because the spread of the laps in a stint is ten to
seventeen seconds and the ruined laps are in it.

The best lap is the estimator that carries the signal. It is the closest
the car got to what it can do, and across the rounds the best laps scatter
by a few hundredths of a second, so a difference of half a second is many
times what the driving alone produced.

## Decision

The search ranks by the car's behaviour, and the lap time is the report.

Every round records the best lap, the median lap, the number of laps and
the pace, so that the reader can see the shape of the stint and not only
its best moment. The atlas measures how much the best lap of a round moves
on its own on this car at this track, from the rounds that were measured
here, and the round's report says how many times that the difference is.

Below three rounds there is no yardstick, and the tool says so rather than
guessing one.

The mean lap time is not used to rank anything. A ruined lap is worth a
lot to the mean and nothing to the median, and the median of a stint is
dominated by the mistakes rather than by the car.

## Consequences

- A change that is worth a tenth of a second is not called a result on the
  lap time, and the tool does not pretend otherwise. The measures are what
  say a change worked.
- The fastest setup the loop leaves the driver with is the fastest
  *measured*, and the numbers it rests on are printed with it.
- The lap-time scatter is learned from the rounds on this car at this
  track, so it grows more trustworthy as the atlas fills, and it says
  nothing at all until there are three rounds.
- The rounds have to be driven by the same driver to be comparable. The
  game's own autopilot drives every round of the loop, so they are; a stint
  the driver drove is not a yardstick for a stint the autopilot drove.
