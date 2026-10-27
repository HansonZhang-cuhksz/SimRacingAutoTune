# ADR-0008 — The patch's interface, read from the game, and the car it will not take

- Status: accepted
- Date: 2026-10-27
- Decided by: measurement, on the reference machine

## Context

The Custom Shaders Patch's custom-AI interface lets an external program drive
a car: the program opens a shared memory file of controls, the patch takes
that car's controller over and feeds it the program's inputs, and the patch
publishes the car's state back. The tool uses that interface as its reference
driver (`ADR-0006`).

On 27 October 2026 the interface was used on this machine for the first time.
The patch saw the request and published the car's state, and the car ignored
the controls: a request for full throttle left the car standing still with the
game's own brake on, and the car's inputs stayed the game's own for five
minutes.

The measurements, in order:

- The request has to exist before the session starts. A request opened while
  the session is running is never seen, because the patch looks for it when
  the session's cars are set up. With the request open first, the patch
  publishes the state file for the car.
- The three structures' layouts were read out of the patch's own description
  and then checked against a live session. The controls are 72 bytes: the
  throttle first, the brake second, the three clutch flags at offsets 41 to
  43 and the shift flag at 68. The session control is `SimState.v0` with four
  bytes and `SimState.v1` with eight. The car's state is 672 bytes, with five
  numbers of damage and the four wheels after them. The reader had been
  handing the wheels' numbers to a second unpacker, so every drive stopped at
  the first wheel, and the session control was written to a name the patch
  never reads.
- The track has to allow the manipulation: `[_EXTRA_PERMISSIONS]
  ALLOW_CUSTOM_AI_MANIPULATION=1` in its `surfaces.ini`, and the track has to
  be marked for the extended physics, which is the `extended-` prefix on the
  `WAV_PITCH` of its first surface.
- The car has to be marked for the extended physics as well. The patch's own
  documentation is plain about it: *"all physics extensions require
  specifically modified car data"*. The car's `car.ini` says so in its header,
  where the version carries the `extended-` prefix.

Every one of those conditions was met on this machine, and the car still did
not move. The BMW Z4 GT3 at Magione was marked on the track and not in the
car. The Cadillac CT5V Blackwing at Miami F1 is marked in both, and the car
did not move either: the patch published the state's numbers and the car's
inputs stayed the game's own. The same happened with the second car of the
session, with the patch's own configuration copied into the user's folder,
and with the session restarted with the request open.

On this machine exactly one car carries the mark: the Cadillac CT5V
Blackwing, whose `car.ini` says `VERSION=extended-2`. The ninety-seven other
cars with physics say `VERSION=1`, the Z4 GT3 among them.

## Decision

The program does the whole sequence up to the point where the patch takes
the car, and reports what it sees.

The program opens the request for the car, starts the game, waits for the
session, and reads the patch's state. It checks the car's place against the
racing line it was asked to follow, so a session on another track is refused
rather than driven into the scenery. It counts a lap only when the car has
been moving, because a session that starts again puts the car back at the
line, and the jump of the fraction of the lap is not a lap. The lap time is
the program's own clock between two counted laps, because the patch does not
publish the lap time where its own description says it is.

The program does not claim a lap it has not measured, and it does not say the
car was driven when the car stood still.

## Consequences

- The car is not driven yet. The remaining route is the patch's own scripting
  interface, which can override the steering and the pedals of the user's car
  directly, and which does not ask the car to be marked for the extended
  physics.
- The reference case on this machine is the Cadillac CT5V Blackwing at Miami
  F1: the one car and the one track that are both marked. The Z4 GT3, the car
  the atlas was built on, is not marked and cannot be driven by a program as
  it stands. Marking it means changing the car's own packed data, and it
  changes the car's physics, so it is a decision for the owner of the game and
  not for the tool.
- The program starts the game by itself. The request for the car is open
  before the game is started and the session comes up from the game's own
  session file. Nothing in the game is written by the program; the marks in
  the game's files are the owner's (`ADR-0006`).
- The tool measures what the patch publishes, so a session's lap accounting
  and its balance come from the same source whether the car was driven by the
  program or by a person.
