# ADR-0013 — The damper bands come from the car's own declaration

- Status: accepted
- Date: 2026-10-28
- Decided by: implementation, on evidence from a real session

## Context

A damper is read by velocity. The game's damper settings for a car are two
numbers for each direction: one for the branch below a velocity and one for the
branch above it, and the velocity between them is written in the car's own
`suspensions.ini`. The P0 exit gate asks for the damper histograms, and a
histogram needs those boundaries.

Requirement R11 forbids a list of parameter names written in the code, and the
same reasoning applies to a velocity: a boundary written by this tool is not the
boundary the next car runs on. So the band has to be read from the car's file.

Two further questions had to be answered before any number could be reported:
which direction is which, and what the log can actually show.

## Evidence

From the newest session on disk (`var/telemetry/ac-20261027-222010.csv`, 404
samples at 40.4 Hz, `bmw_z4_gt3`):

- The car declares 0.060 m/s for bump and 0.120 m/s for rebound, on both axles,
  in `DAMP_FAST_BUMPTHRESHOLD` and `DAMP_FAST_REBOUNDTHRESHOLD`.
- No car in this installation has a damper file inside its `data.acd`, so the
  thresholds in `suspensions.ini` are the only declaration available.
- `damper_travel` is genuinely one series per corner. `suspension_travel` is the
  default corner repeated four times over, so the two channels are not
  interchangeable.
- The travel rises as the ride height on the same axle falls: r = -0.83 front,
  -0.94 rear. So a rising rate is the suspension compressing, which is bump, and
  a falling rate is the wheel returning, which is rebound.
- The channel is written to four decimal places. Its step is 0.0001 m, which
  resolves a rate to 0.0008 m/s across a five-sample window, and the scatter of
  the smoothed rate on this session is 0.0066 m/s.
- `damper_force`, `bumpstop` and `spring_force` read zero on every sample,
  because the patch's per-car physics is switched off. That is not the same as
  the stop never being used.

## Decision

1. **The boundary is read from the car's file.** The reader takes any key that
   names a threshold, takes the direction from the word the key itself holds
   (`BUMP` or `REBOUND`) and the axle from the section name. There is no list of
   key names. A car that writes no boundary for a direction keeps one band for
   that direction, and the histogram names the directions it did not divide.
2. **A boundary of zero is the car's answer and is kept.** The `tatuusfa1`
   writes `DAMP_FAST_BUMPTHRESHOLD = 0.0` in `[FRONT]`, which says the branch
   begins at zero. Refusing that value made a car that can be driven unreadable.
   A zero boundary is not used to choose the smoothing window, because every rate
   the channel can show is above it.
3. **The measured quantity is the rate the travel moves at**, taken across a
   window of five samples, and the window is lengthened — to at most forty
   samples — until the boundary is ten times finer than one step of the channel.
   A boundary that cannot be resolved against the channel's own step is refused.
4. **The direction is read from the data**, as the evidence above settled it.
5. **The samples counted are the ones where the corner was on the road**, using
   the 150 newton line the features layer already has. The balance layer's corner
   filter is not used here, because a kerb hit is exactly the fast-bump event the
   histogram is meant to see.
6. **A channel that reads zero on every sample claims nothing**, and a group of
   four corner columns holding one series is refused as the default corner
   repeated.

## Consequences

- The band names the rule book can use are the car's own words. A rule that names
  a share for a direction the car does not divide finds nothing, and the answer
  says so rather than inventing a band.
- A band the car declares but a lap never visits reads as zero, which is a
  measurement. On the session above the front's fast-bump share is 0.0: the rate
  never reached the boundary this car declares. That reading is the falsifier the
  damper rule carries, and it is the reason a share cannot be reported as nothing.
- On that session about three quarters of the samples sit below the channel's own
  floor and are counted as samples the log cannot resolve, not put in a band. The
  counts are printed with the shares, so the reader can see how much of the lap
  the measure rests on.
- The shares are fields of `LapBalance`, which is the path the verification reads,
  so a damper signature can be checked against measurement.
- The tests refuse a missing channel, a channel that is the default corner
  repeated, a channel with no variation, a rate below the channel's own step, a
  key that is not a velocity and a negative boundary.
- A session the game did not count is measured as one block, and the histogram
  says which lap it rests on.
