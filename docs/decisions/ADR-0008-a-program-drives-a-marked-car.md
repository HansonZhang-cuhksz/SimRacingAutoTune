# ADR-0008 — A program can only drive a car that the car is marked for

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
The patch saw the request and published the car's state, but the car ignored
the controls: a request for full throttle left the car standing still with
the game's own brake on, and the state file stopped being written after ten
updates.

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
  numbers of damage and the four wheels after them.
- The track has to allow the manipulation: `[_EXTRA_PERMISSIONS]
  ALLOW_CUSTOM_AI_MANIPULATION=1` in its `surfaces.ini`, and the track has to
  be marked for the extended physics, which is the `extended-` prefix on the
  `WAV_PITCH` of its first surface.
- The car has to be marked for the extended physics as well. The patch's own
  documentation is plain about it: *"all physics extensions require
  specifically modified car data"*. The car's `car.ini` says so in its header,
  where the version carries the `extended-` prefix.

The BMW Z4 GT3 at Magione was marked on the track and not in the car, and it
did not move. The Cadillac CT5V Blackwing at Miami F1 is marked in both, and
it drove: two laps of its own accord, with the program writing the controls
and nothing else.

On this machine exactly one car carries the mark: the Cadillac CT5V
Blackwing, whose `car.ini` says `VERSION=extended-2`. The ninety-seven other
cars with physics say `VERSION=1`, the Z4 GT3 among them.

## Decision

The tool drives the cars the patch can drive, and it says so plainly when it
is asked to drive a car that cannot be driven.

The car is checked against the car's own files before the game is started: the
version in the car's `car.ini` has to carry the `extended-` prefix, and the
track's `surfaces.ini` has to allow the manipulation and carry the extended
mark. A car or a track that fails the check is refused with the reason,
because the patch would not take the car over and the session would be spent
without a measurement.

The reference case on this machine is the Cadillac CT5V Blackwing at Miami
F1: the one car and the one track that are both marked.

## Consequences

- The driver drives the cars the patch can drive. On this machine that is one
  car, so the tuning loop can run end to end on that car and track.
- The Z4 GT3, the car the atlas was built on, cannot be driven by a program as
  it stands. Marking it means changing the car's own packed data, and it
  changes the car's physics, so it is a decision for the owner of the game and
  not for the tool.
- The program starts the game by itself. The request for the car is open
  before the game is started, the session comes up from the game's own
  session file, and the patch takes the car over. Nothing in the game is
  written by the program; the marks in the game's files are the owner's
  (`ADR-0006`).
- The lap times the patch publishes are not where the patch's description
  says they are, so the tool reads the lap times from the game's own channels
  in the log rather than from the state file.
