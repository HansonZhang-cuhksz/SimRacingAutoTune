# ADR-0006 — The reference driver is the Custom Shaders Patch's custom AI, not the game's own AI

- Status: accepted
- Date: 2026-10-25
- Decided by: implementation, on evidence from the reference machine and the patch's own documentation

## Context

The goal is a program that finds a setup by itself. Everything it does has to
be measured, and a measurement needs a driver. The plan had this as question
Q1: *can an Assetto Corsa session be started and laps restarted
unattended?* Until that is answered, every experiment costs the driver half
an hour at the wheel, and the experiments are serial, because a change is
made one at a time.

There are two things that could drive the car: the game's own AI, or an
external program.

**The game's own AI** follows the track's AI spline and drives traffic cars.
The `new_behaviour.ini` extension on this machine has `[AI_FLOOD] ENABLED=1`,
so in Track Day the AI cars run the spline around the player. They are
other cars, though. The `AI=auto` switch that lets the AI take over a slot
belongs to the dedicated server, not to a local session.

**An external program can drive the car.** The Custom Shaders Patch, which
is installed on this machine, exposes a custom-AI interface: an app creates
a shared memory file, `AcTools.CSP.NewBehaviour.CustomAI.CarControls0.v0`,
and fills in the throttle, the brake, the clutch, the steering, the gear
requests, the aids. The patch then swaps that car's controller for one fed
from the file, and publishes the car's state in
`AcTools.CSP.NewBehaviour.CustomAI.Car0.v0`: the velocity, the accelerations,
the position, the gear, the rpm, the fuel, the damage, the lap time, the
best lap time, the position on the AI spline, the centre of gravity height,
and, per wheel, the contact point, the contact normal, the load, the
pressure, the core temperature, the camber in radians, the slip angle in
degrees, the slip ratio and the wear.

The patch also publishes a simulation control file,
`AcTools.CSP.NewBehaviour.CustomAI.SimState.v1`, with `pause`,
`restart_session`, `disable_collisions`, `extra_sleep_ms` and `time_scale`.

On this machine the patch is version 0.2.11, which has both the custom-AI
interface and the time scale.

Two things have to be true for it. `[CUSTOM_AI] ENABLED=1` in
`assettocorsa/extension/config/new_behaviour.ini`, which is already set on
this machine, and the track has to permit it: `surfaces.ini` needs
`[_EXTRA_PERMISSIONS] ALLOW_CUSTOM_AI_MANIPULATION=1` and extended physics.
Magione's `surfaces.ini` has neither yet, so the permission is a
per-track opt-in that has to be added.

## What else the patch brings

The patch also adds about two hundred functions to the game's own Python
API, and several of them are channels the game does not publish at all:
the suspension travel and the bump stop displacement, the spring and damper
forces, the damper travel, the tyre's carcass temperature and the inner,
middle and outer surface temperatures, the toe, the ride height and the
static deflection, the aerodynamic roll and downforce and drag, the brake
pressure and the brake core temperature, the chassis yaw angle, the
mapping between world coordinates and the spline, and the tyre's own ideal
pressure.

That is the measurement layer's missing half. The damper histograms and the
thermal state that the P0 exit gate asks for are exactly what these are,
and the game's own `acsys.CS` channels do not carry them. The slip angle
arrives in degrees and the camber in radians, so the two units the
telemetry could not establish arrive with their units attached.

## Decision

The reference driver is the patch's custom-AI interface, and the tool
writes the controls itself, following the AI racing line the tool already
reads (`ai/fast_lane.ai`, decoded by `ac/tracks.py`).

The reasons:

- The driver has to be *the same* every time. A human's pace moves as they
  learn, and that movement is exactly what makes a lap-time comparison
  between two sessions ambiguous: the anti-roll bar change was worth
  0.64 s at the peak, and the qualifying laps got 24 % tighter over the
  same two sessions, so the car got slower while the driver got better. A
  fixed driver removes the ambiguity rather than arguing about it.
- The interface already exists on this machine and needs a per-track
  permission rather than a new piece of software.
- The state it publishes is richer than the game's own API. It carries the
  camber in radians and the slip angle in degrees, which settles two open
  questions the telemetry could not: what unit the game stores a camber in
  (`ADR-0005`) and what unit the slip channel is in, which has been
  reported in raw units because nothing established it.

The game's own AI is not used as the reference driver. It is a traffic
driver, and it is a black box whose behaviour the tool could not hold
constant between two setups.

## Consequences

- Question Q1 is answered. A session can be restarted and laps can be run
  without a human, and a change can be applied and measured in one
  automated sequence: prescribe, write the setup, restart the session, let
  the driver run the line, read the state, compare against the prediction.
- The experiments stop costing the driver time. That is what made the
  anti-roll bar and spring tests serial, and the atlas and the optimizer
  need many more of them than a person will drive.
- The track permission is a per-track change in the game's own files, so
  the tool cannot grant it to itself. It is one file the user edits, once
  per track, and the tool says so when it finds a track that does not
  permit it.
- The reference driver is a tool, not the deliverable. The deliverable is
  the setup the program finds; the driver is how it measures.
- The tool gains a live channel: the state file carries the lap time, the
  best lap time and the spline position directly, so a live session needs
  no log file at all.

## Alternatives considered

- The game's own AI driving the player's car: rejected, because it is a
  traffic driver, and the interface that would take a slot over belongs to
  the dedicated server.
- The human driving, and the tool reasoning around the noise: rejected
  because the noise is not noise but learning, and it does not go away.
- A reference driver written from scratch against the game's shared memory:
  rejected because the patch's interface already does this, and it also
  publishes the state the tool needs.
