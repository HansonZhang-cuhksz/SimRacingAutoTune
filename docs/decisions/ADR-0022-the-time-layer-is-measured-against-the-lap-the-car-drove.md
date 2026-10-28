# ADR-0022 — The time layer is measured against the lap the car drove

- Status: accepted
- Date: 2026-10-28
- Decided by: the session of 28 October 2026, over the log of 27 October 2026

## Context

The plan asks for a quasi-static speed-profile evaluator over the reference
line, calibrated against telemetry. The research document is clear that such
a model cannot be trusted in absolute terms: a quasi-static model leaves out
the tyre temperature at the start of the lap, the weight transfer under
braking and traction, and the grip lost to combined slip, and those are
exactly the things that decide the difference between two setups.

What the model has to be is a ranking device: between two mechanically valid
alternatives it has to choose correctly. That means the model has to be
right about the *difference*, not about the absolute lap time.

Three things were measured before anything was built, and they decided the
shape of the model:

* The car's own aero tables reproduce the downforce the car actually
  carried. At 220 km/h the tables give 6081 N and the log shows 6082 N of
  downforce over the car's weight. The aero half of the time layer is
  therefore the car's own data, and it is trustworthy.
* The path the reference driver took is in the log, in the yaw rate the car
  turned at against the speed it was going. It lines up with the corners
  the track itself names: Traliccio, Vecchi Box, Tornantino, Curva Muro,
  Zampini and Prima Esse all land where the game's own section file says
  they are.
* The braking is limited by the tyres, not by the brakes. The car declares
  4000 Nm of brake torque, which is 9 m/s² of deceleration, and the car
  actually does 15 to 18 m/s². A model that takes the declared torque at
  its word brakes far too early and loses three seconds a lap.

## Decision

The time layer is measured against a lap the car actually drove.

The reference is the fastest lap the game counted: the path the reference
driver took, the speeds it took it at, and what the car could do under
braking and under power at each speed. Which limit governed the car at each
point is read from the log: a car that is slowing down is braking, a car
that is turning hard is held by the tyres, and anything else is pulling.

The model then works out the lap with a setup in front of it. The corner
speeds are scaled by the change in the load, because a cornering speed goes
with the square root of the load on the tyres. The braking and the traction
are re-solved on the new profile, so the braking point moves when the corner
it leads to moves. The only thing the model adds to the measurement is the
car's own aerodynamics.

The consequence is that the baseline reproduces the measured lap by
construction, and the number the tool reports is the difference the model
can see. On the Z4 GT3 at Magione the model gives 71.524 s against a
measured 71.532 s, a difference of 8 milliseconds.

## Consequences

- The model says nothing about a change that does not touch the
  aerodynamics, and it says so rather than inventing a number. A spring
  rate, a damper or a pressure is outside what this model can price.
- The ride height is not covered either: the aero tables carry how much of
  the downforce the height takes away, but the car's setup gives the ride
  height as a rod length, and the conversion between the two has not been
  derived from the car's own files.
- A change is measured against the setup the reference lap was driven with.
  The same change on another car, or on another track, is a different
  question, and the reference is per car and per track.
- The model's answer is a ranking, and its own error is reported next to
  the measurement it was checked against.
- The measured grip is stronger than the model needs: the car pulled 1.33 g
  of lateral acceleration as an average over the corners and 1.85 g at the
  fast ones. A model that carried the weight transfer would not need the
  corner speeds to be scaled at all.
- The prescription asks the model before it offers a change. A change the
  model says costs more than the lap time moves on its own here is passed
  over with the reason, and a change it says gains is carried with the
  worth, because a mechanic who can price a change should say so.
