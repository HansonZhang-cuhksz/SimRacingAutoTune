# ADR-0043 — The pace decides whether a direction is worth repeating

- Status: accepted
- Date: 2026-10-29
- Decided by: a live search that stopped after one round
- Relates to: ADR-0021, ADR-0040

## Context

A three-round search was driven from a closed game. Round one drove eight laps,
recorded a baseline of 71.666 s, and then the search said:

```
nothing more to change on this car:
  TOE_OUT_LF: TOE_OUT_LF was moved from 4 to 3 on 2026-10-29 and unclear; it
  will not be moved again in that direction
  DAMP_BUMP_LF: DAMP_BUMP_LF has already been at 8 here: confirmed on 2026-10-29
  ARB_FRONT: ARB_FRONT was moved from 4 to 1 on 2026-10-26 and the car was
  0.641 s slower; it will not be moved again in that direction
```

Two of those refusals are right. `DAMP_BUMP_LF` is already at the value that
was confirmed, so there is nothing to repeat. `ARB_FRONT` made the car 0.641 s
slower, and a direction that costs time is not offered again.

The first is wrong. `TOE_OUT_LF` 4 → 3 was refused because the car's behaviour
came out **unclear** -- and the pace of those same two rounds says the car was
**0.049 s a lap quicker**, against a yardstick of 0.047 s.

That is not a coincidence, it is the expected outcome. The behaviour measures
scatter by about 0.03 lap to lap and a click of toe moves them by about 0.014,
so a change that works is very likely to come out unclear. A refusal that reads
only the behaviour therefore stops the search on its first good change, and
this one did: three rounds were asked for, one was driven, and the answer was
"nothing more to change" about a car that had just been made quicker.

## Decision

**A direction is refused by what the evidence says, and the pace is evidence.**

In that order:

1. If the pace says the car was quicker by more than the driving could have
   made it, the direction is **not** refused. It is working, and the next
   round should go further.
2. If the pace says the car was slower by more than that, the direction is
   refused, and the reason quotes the pace.
3. A prediction that was **falsified** is refused whatever the pace said: a
   measure that moved the wrong way is not a gain.
4. A behaviour verdict of **unclear** is refused only when there is no pace to
   ask. With no measure able to see the change, the honest answer is that it
   was tried and said nothing.

**The pace is kept in the atlas.** `pace_difference_s` and `pace_limit_s` are
written beside the other measures. They were being held on the record and never
written into the file, so a search that stopped and started again read an atlas
with nothing in those fields -- and would have refused a gain it had already
measured.

## Consequences

- The search no longer stops on its first working change. `TOE_OUT_LF` 4 → 3
  becomes a direction that can be taken further, to 2.
- The refusal and the decision to take a change back out of the car are now
  answered by the same measure. Before this, a change the pace could see as a
  loss was kept in the car, and a change it could see as a gain was refused for
  the next round.
- What this does not fix: the behaviour verdict is still unclear for a change
  this small, so the *mechanism* of a change remains unconfirmed. That is
  honest and it is a different question from whether the car got faster.
- What it costs: a search can now walk further in one direction on the strength
  of the pace alone. The card that stops it is the pace saying it lost time, or
  the value having already been measured at the next step.

## It took a third fault to make it hold

The first version of this read the **first** record in a direction and decided
on that. It was not enough, and the live run said so: after the search had
advanced to `TOE_OUT_LF` 3 -> 2 and measured it, it stopped again with

```
nothing more to change on this car:
  TOE_OUT_LF: TOE_OUT_LF was moved from 4 to 3 on 2026-10-29 and unclear
```

The same change is recorded more than once -- a manual `verify` and a round of
the loop both write it -- and the records made before the pace was kept have
nothing in that field. Reading only the first found one of those and refused a
direction the atlas also held a measured gain for, 0.027 s a lap.

So every record in the direction is read now, and the rule is: a direction is
not refused when **any** record in it shows a pace gain the driving could not
have made. The other way, a direction is refused when any record shows a pace
loss of that size, and a falsification refuses whatever the pace said.

With that, the state on this machine is: `TOE_OUT_LF` 3 -> 2 refused because
the value 2 has already been measured, and 2 -> 1 open. Which is where a search
that has taken one click at a time from 4 to 2 belongs.

