# ADR-0024 — The pressure law is not measured from this log, and the sweep that would measure it

- Status: accepted
- Date: 2026-10-28
- Decided by: the log of 27 October 2026, read two ways, and the answer both gave

## Context

The tuning order starts at the tyre pressures. The time layer prices the
wings and the ride height, which are the adjustments the car's own aero
tables describe, and it says nothing about the pressures, so the model is
silent exactly where the search begins.

The car declares its ideal pressure, `PRESSURE_IDEAL=26`, and a number its
own comment calls the loss of tyre footprint with pressure rise,
`PRESSURE_D_GAIN=0.005`. How those combine into a law of grip against
pressure is not written down anywhere the tool can read.

The log looks like it should settle it. It carries the pressure each tyre
ran at, which moved from 23.2 to 27.6 psi during the session, the
temperature of each tyre, the load it carried, and the lateral acceleration
of the car. Two attempts were made to read a law out of that.

## What was measured

The grip coefficient was taken as the lateral force over the load the tyres
carried, on the samples where the car was cornering at more than 0.8 g above
70 km/h, and the car's own curve of grip against temperature was divided out
so that what was left against pressure is the pressure.

The first attempt binned every cornering sample by pressure, and found no
shape at all: 1.10 to 1.20 with no order to it. That comparison mixes a fast
sweeper with a hairpin, and the corner type moves the grip far more than a
pound of pressure does.

The second attempt held the corner fixed, which is the tightest comparison
the log can give: within one named corner across the laps of a session, the
geometry does not change. Six of the ten named corners fall with pressure,
three rise, and one falls then rises. The pressure at which the most samples
sits holds 50 % to 92 % of that corner's samples, so no corner was measured
across its range evenly.

## Decision

The pressure law is not derived from this data, and the model continues to
say nothing about the pressures.

Three reasons, and each of them alone is enough:

1. **The range is too narrow.** The pressures moved 4.4 psi across the whole
   session, and a corner's samples span 2 to 3 whole psi. A peak at the
   ideal pressure and a fall of a fraction of a per cent per psi are inside
   the scatter at that width.
2. **The samples are not spread across the range.** One pressure holds half
   to nine tenths of every corner's samples, so the comparison is between a
   large group at one pressure and small groups at its neighbours.
3. **The pressure is not independent of the session.** A lap pushed harder
   heats the tyres more and burns more fuel, so the pressure rises as the
   fuel load falls and the track rubbers in. Neither of those is divided
   out, and both move the grip over the same span as the pressure does.

The temperature itself turned out to be the smallest of these. The session
ran from 74 to 100 °C, and the car's own curve maps that span to a 3 %
change in grip, which is real and is divided out. It is recorded here
because the first attempt at this measurement would have blamed the
temperature for an effect it only accounts for a small part of.

## What would settle it

A controlled sweep: the same car, the same track, the same reference driver,
with only the cold pressures changed between stints, and several laps at
each setting. The reference driver is what makes it controlled, because the
line and the inputs are then the same at every pressure. That is a stint the
loop can drive itself, and it is the first stage of the tuning order, so it
is the first sweep worth spending on the first live session.

The measurement it produces belongs in the atlas as a prior, because the
answer is per car, per compound and per track temperature.

## Consequences

- The time layer's coverage is the aerodynamics and nothing else, and that
  is now a decision with a reason rather than an omission.
- The first automatic drives have a purpose beyond finding a setup: they
  measure the pressure law the model cannot otherwise have.
- The grip a corner is taken at varies between corners by about 20 % even
  after the temperature is divided out, which says the car is not at one
  uniform limit round the lap. That does not weaken the model's answer,
  because the model reports a change and a proportional change in the limit
  scales every corner alike; it does say that an absolute grip prediction
  would need the path, and the model does not make one.
