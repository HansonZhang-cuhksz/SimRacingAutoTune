# ADR-0040 — The pace of two rounds, compared lap for lap

- Status: accepted
- Date: 2026-10-29
- Decided by: a measurement on the laps of the first live run
- Relates to: ADR-0019, ADR-0021, ADR-0025

## Context

The first live run of the whole loop made a change and measured it, and said
the change was **unclear**:

```
the change TOE_OUT_LF 4 -> 3
  grip 1.215 -> 1.217 (+0.002)
  entry_understeer_ratio: 1.5096 -> 1.4957 (falls)
unclear: nothing moved further than the car scatters on its own
  best lap 71.686 s -> 71.612 s (-0.074 s)
  the best laps of the rounds measured here move by 0.225 s on their own, so
  this difference is 0 times that
```

The car was quicker. The tool could not see it, and there were two reasons.

**The yardstick was made of the wrong rounds.** It was the median absolute
deviation of the best laps of every round ever measured on this car at this
track: two rounds the tool drove on 29 October, and four rounds the owner
drove on 26 and 27 October. A person's laps and the game's autopilot's laps
are not the same measurement, and a yardstick made of both measures the two
drivers rather than the car. That is where 0.225 s came from; the autopilot's
own rounds scatter by 0.01 s.

**The measure could not see a change that small.** The verdict is made on the
car's behaviour -- the grip, the understeer ratio -- because the rule book
says what should happen to the behaviour when a change is made. Measured over
the rounds of this run, the understeer ratio at the entry of the corners
scatters by about 0.03 from lap to lap, and a click of toe moves it by about
0.014. With eight laps a round, that difference cannot clear twice the
scatter, and the tool was right to say it could not tell.

The lap time was the measure that could see it, and the tool was not using it
as one.

## Decision

**The two rounds' own laps are compared with each other.** The pace of the
round before the change and the pace of the round after it, over the laps that
are the car on the track, and the difference is measured against the scatter of
those laps: the standard error of the difference of the two means, and the
difference has to clear twice it.

**The lap out of the pits is left out.** The game counts the first lap of a
session from the moment the car leaves the pits, so that lap is a run down
the lane and a lap, and the two together are not a lap of the car on the
track. Measured: 80.074 s against a lap time of 71.7 s, in every round. The
game's own counter says which lap that is -- it is the one it numbered one.

**The pace is evidence about the car when the tool drove the stint.** The
autopilot drives the same line every lap, so the pace it keeps is the car's.
A person learning the track gets faster lap by lap, so a lap time over a
person's laps is the person's. The comparison is only made over rounds the
tool drove itself.

**One yardstick for both decisions.** The limit each round reports is kept in
the atlas, and the refusal to offer a direction again is measured against
those limits. The decision to take a change back out of the car and the
decision to stop offering that direction are then answered by the same
numbers, which is what they are supposed to be.

## Consequences

- The same two rounds, read the new way: seven laps then seven, the car was
  0.049 s a lap quicker, and the driving alone moves it by 0.047 s. The
  change is a result.
- A change the pace can see is kept and said to be a gain; a change the pace
  can see to be a loss is taken back out of the car before the next round.
- The margin is thin, and it says so: the gain is 0.049 s and the yardstick
  is 0.047 s. A change this small needs more laps to be certain of, and the
  tool says what it found rather than rounding it up into a claim.
- What this does not do: it does not make the behaviour measures more
  sensitive. The understeer ratio still scatters by more than a click of toe
  moves it, and a verdict about the *mechanism* is still going to come out
  unclear at this number of laps. That is honest, and it is a different
  question from whether the car got faster.
- What it costs: the comparison is made on the rounds being compared rather
  than on a history of rounds, so it says nothing about how this car behaves
  on another day. The atlas's history is still what the refusal uses, and it
  is measured on the rounds the tool drove.

## What a round of a given size can see

The comparison calls a difference a result when it clears twice the standard
error of the difference of the two means, so the smallest change a round can
see follows from how many laps it drove and from how much the car's own laps
scatter. Measured on this car at Magione, over the 82 laps of a clean session:
the standard deviation of a lap is **0.0447 s**, and the spread is 0.197 s.

| laps a round | smallest change it can see |
|---|---|
| 4 | 0.063 s |
| 8 | 0.045 s |
| 12 | 0.037 s |
| 16 | 0.032 s |
| 24 | 0.026 s |
| 40 | 0.020 s |

So the default of eight laps a round can resolve about **0.045 s**, and the
changes this car has actually been given are worth 0.027 to 0.077 s. The
search is therefore working at its own resolution limit rather than well
inside it, which is the honest description of why it converges slowly: a round
of eight laps can see a click of toe and cannot see two clicks of it
separately.

The same table says what a finer search would cost. Sixteen laps a round
resolves 0.032 s and takes twice the driving; twenty-four resolves 0.026 s and
takes three times as much. There is no free resolution: it is bought with
laps, and the tool does not pretend otherwise.

Before the pit laps were left out of the comparison, the same eight-lap rounds
reported a yardstick of 0.111 s, which would have said a round could see only
a tenth of a second. The difference between 0.111 and 0.045 is a car standing
in its pit box being counted as a lap of the car on the track.

