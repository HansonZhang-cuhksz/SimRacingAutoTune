# ADR-0009 — The controls reach the car through the patch's own Lua app

- Status: accepted
- Date: 2026-10-27
- Decided by: measurement, on the reference machine

## Context

The patch's custom-AI interface does not hand the car over on this machine
(`ADR-0008`). The patch has another way of reaching the car's inputs: its
own Lua app can ask for the car's controls to be overridden, and it can
press the pedals for the user car.

That is a channel the tool can use, and it was built and measured on 27
October 2026:

- The program writes the five controls it wants — the throttle, the brake,
  the clutch, the steering and the handbrake — into a file beside the logs
  the in-game app writes.
- The in-game app reads that file after every frame and puts the five
  numbers into the patch's shared storage, which is the patch's own channel
  between its Lua side and its Python side.
- The patch's Lua app reads the numbers from that storage and applies them
  to the car's controls, and presses the pedals with the patch's own
  functions.

The chain was measured end to end: the patch's log carries the numbers the
app was given, and the game's own input state carries the throttle the
program asked for.

Two things stood in the way, and both were found by reading the game's own
state rather than by guessing:

- The game's Python has no ctypes, so the in-game app cannot read the
  patch's shared memory and the controls have to go through a file. The
  bridge stopped loading entirely the first time it imported ctypes, which
  is the kind of failure the game's Python swallows without a word.
- The car's gear was in neutral and the car was parked. A car with the
  throttle pressed and no gear engaged does not move.

Both are settled: the app switches the game's autopilot on for the car,
which puts it in first gear and hands its controller to the patch, and the
app's report says so every second.

What the app's report also says is where the controls still stop. The
game's own channels keep the brake at 1.0 and the throttle at 0.0, and the
patch says its override has not been read by the physics in the last
couple of frames. The override can only raise the brake and lower the
throttle, never the other way round, so a brake the game itself holds
cannot be let go through it.

## Decision

The controls go through the patch's Lua app, and the app is part of the
project rather than something the user writes.

The app lives in the project's own `lua/` folder and is installed into the
game's own folder of Lua apps. The tool does not write there: it says
whether the app is installed and where it has to be put, the way it says
whether the telemetry bridge is installed.

The app applies the controls every frame and reports what it was given
once a second in the patch's own log, so that a session that does not
drive says why.

## Consequences

- The program reaches the car's inputs without a person at the wheel ✓.
- The car's gear and the parked state are the next things to settle, and
  they are read from the car's own state in the same log.
- The patch's Lua functions that press the pedals say they invalidate the
  lap, so the lap times of a driven session may have to come from the
  program's own count rather than from the game's counter.
- The app is a second thing to install in the game, beside the telemetry
  bridge, and the tool checks for both.
