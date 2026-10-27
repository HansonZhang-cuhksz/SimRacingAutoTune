# ADR-0010 — The game's own autopilot drives the car, and the app is cut down to the one call that works

- Status: accepted
- Date: 2026-10-27
- Decided by: measurement, on the reference machine

## Context

Two things were left open by `ADR-0008` and `ADR-0009`: the car would not move
when the program drove it, and the app that was supposed to drive it stopped
the game.

The patch's own settings answer part of the first question. The patch has a
switch in `[PHYSICS_EXPERIMENTS]` of `general.ini` called `EXTENDED_PHYSICS`,
which is off by default: the patch's own physics runs only for the cars whose
data asks for it. The car's own `car.ini` says so in its header, where the
version carries the `extended-` prefix. On this machine exactly one car of the
ninety-eight carries it — the Cadillac CT5V Blackwing, `VERSION=extended-2` —
and the ninety-seven others, the BMW Z4 GT3 among them, say `VERSION=1`. The
bridge logs the car's own physics as a channel, and the Z4 GT3's sessions read
`extended_physics=0` throughout.

The second question was settled by a session that was not looking for it. On
27 October 2026, at 21:44, the Z4 GT3 drove seventeen laps at Magione in a row,
each between 71.5 and 73.6 seconds, with the game's own lap counter running
from zero to seventeen and not one lap invalidated. What drove it was measured
from the inputs:

- the throttle was at its maximum in 55 % of the samples and the brake above
  0.9 in 10 %, and the two were never on together;
- the gear went from one to seven and the steering reached both locks.

That is the game's own driver on the racing line, and the program was not
driving: the program's inputs for that session were the throttle at its
maximum and the brake at nothing, and the car did the opposite of what the
program asked at every corner. The app was installed two minutes before the
session began, and the one thing it does that reaches the game is to hand the
car to the autopilot.

The app that stops the game grew out of the attempt to drive the car by hand.
It used the patch's control override, the patch's forced pedals and the
patch's gear helper. Each of those reaches into the physics of the car, and
how much physics a car has depends on the patch's own settings: on a car
without the patch's physics, a call that asks the physics a question has no
physics to answer it. The patch moved the app aside on 27 October at 15:56,
which is what it does with an app that has stopped the game, and the version
that did it was never committed, so the call cannot be named from the record.
The one call that is known to work is the one the autopilot uses.

## Decision

The game's own autopilot drives the car. The program asks for the laps,
counts them with the game's own counter, and measures them.

The app is cut down to the call that works: it hands the player's car to the
autopilot once, and then says every second what the game made of it. The
control override, the forced pedals and the gear helper are gone, and with
them the calls that reach into the physics of a car that may not have any.

Before the program asks the car to drive, it checks the world: the app has to
be installed in the game and be the one this project ships, the telemetry
bridge has to work, and the patch's own settings are stated. If the app is
missing, was moved aside, or is out of date, the program refuses to start a
stint and says where the app belongs and how to confirm that it took.

The laps are counted by the game's own counter, read from the log the bridge
writes while the session runs. The program's own controller is not offered in
the command line: a car that does not run the patch's own physics cannot be
driven by hand, and the controller is kept in the project for the car the
patch's own physics would make drivable.

The car's own version and the patch's switch are read and reported, because
they answer a different question: whether the program can drive a car *by
hand*. The switch is in the user's own folder and the tool does not write
there — it says where the setting is changed, and the owner changes it.

## Consequences

- The car drives itself, and the laps are the game's own laps: the counter
  that decides whether a lap counts is the game's, and a lap the game does
  not count is not a lap.
- The program no longer holds the wheel, so its own controller is not what
  the measurement is made of. The controller stays in the project for the
  route where the program drives the car by hand, which the patch's own
  physics would make possible.
- The laps are read from the log while the session runs, so a stint that is
  still going on can be counted. The reader was checked against the session
  of the twenty-seven laps: it gives the same seventeen laps and the same
  times as the feature layer.
- The session's own controls now have their own place, so a session can be
  restarted without asking for the car. Asking for the car is what makes the
  patch swap the car's controller for one the program feeds, and the game is
  the driver here.
- The measurement of one setup now carries the game's own driving in it. Two
  setups are compared by the same driver at the same pace, which is what a
  comparison of setups needs, and the driver's own noise is in both.- The autopilot's switch invalidates the lap it is made in, so the app makes
  it once and once only.
- The mark on the car's own data is the owner's decision, because it changes
  the car's physics. Turning the patch's own physics on for every car is the
  same kind of decision, and the tool states where it is set rather than
  setting it.
- The change of setup between two laps is still unconfirmed: the game holds
  the setup in memory and rewrites the file it keeps, so the next round is
  the part of the loop that has not been seen work yet.
