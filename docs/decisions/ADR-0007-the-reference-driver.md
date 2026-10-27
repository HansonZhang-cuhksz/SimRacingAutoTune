# ADR-0007: The reference driver follows the racing line with a pure-pursuit controller

## Context

The program has to measure the car without a person at the wheel. The
Custom Shaders Patch lets an external program drive a car (ADR-0006): the
program writes a file of controls, the patch swaps the car's controller for
one fed from that file, and the patch publishes the car's state back.

That leaves the question of what to write in the file. The patch says only
that the steering is a value from -1 to 1; it does not say which way is
left, and it does not say how the car should choose its speed.

Two things were known before this decision was taken. The patch publishes
the car's position on the track as a fraction of the lap, and the game
already ships the racing line in `ai/fast_lane.ai`, which this project
already reads for the track model. So the controller knows where the car
is on the line without having to match world coordinates at all.

And the sign of the steering was measured rather than assumed. Over the
corner samples of a real session, the lateral force pointed into the
corner in ninety per cent of them, and the steering went the other way in
eighty-seven per cent. The lateral force fixes the direction the line
turns in, and the steering fixes the patch's sign: a positive steer turns
the wheels to the left, as the driver's own hands do.

## Decision

The driver is a pure-pursuit controller over the game's own racing line.

- **Where to point.** A point on the line a fixed distance ahead of the
  car, found from the fraction of the lap the patch publishes. The
  steering angle is the pure-pursuit angle for that point and the car's
  own wheelbase, which the car declares in `suspensions.ini`.
- **How fast to go.** A speed profile along the line: the cornering limit
  at each point from the line's own curvature and the grip the car has,
  then a backward pass so that the car can still stop in time for what
  comes next.
- **What to write.** The steering as a fraction of the car's own steering
  lock, which the car declares in `car.ini`, and the throttle or the brake
  from the difference between the speed limit and the speed the car is
  doing.

The controller is built from the car's own files: the wheelbase, the mass,
the steering lock and the steering ratio all come from the car, not from
numbers written down in the code. A car that does not declare them is
refused rather than driven with a guess.

## Consequences

The driver is a real driver and not a waypoint follower: it looks ahead
on the line, it slows for the corners it can see, and it uses the same
line the game ships. Its accuracy depends on the racing line being in the
game's own parameterisation, which the patch's fraction of the lap
confirms.

The steering sign is measured from one session on one car. It is a
property of the patch and the game, not of the car, so it holds for every
car, but it is written down in the code with the measurement beside it so
that a future reader can check it rather than trust it.

The controller has been tested on a line of known shape and has not yet
been run against the game. What the first live run has to settle is
whether the car follows the line, and whether the game picks up a setup
that was changed between two drives.
