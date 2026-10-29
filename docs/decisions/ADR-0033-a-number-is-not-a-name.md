# ADR-0033 — A number is not a name

- Status: accepted
- Date: 2026-10-29
- Decided by: a defect found in a real log
- Relates to: ADR-0030

## Context

`ADR-0030` had the bridge write the car's name and the track's name into each
log's sidecar, so a log can be checked against the car it is read against. The
bridge asked the game with `ac.getCarName(0)` and `ac.getTrackName()`, and wrote
whatever came back.

The first real log from that build was read today, and its sidecar says:

```
car_name=bmw_z4_gt3
track_name=-1
```

The car question answered with the car's own name. The track question answered
with the number `-1`, at the same moment, from the same code. Both functions
exist in this build of the game -- they are in the executable's own list of
Python functions, next to `getTrackConfiguration` and `getTrackLength` -- so the
answer is not a missing function. It is an error code the game returns where a
name would be.

Two things were wrong with writing it.

The file's whole purpose is to say whose session it was. A track called `-1` is
not a track, so the file claimed a measurement it did not have.

And the tool would have believed it. `acautotune diagnose` compares the track
the log says against the track it is being diagnosed for, and warns when they
differ. Given `-1` it would have warned that the session was driven on `-1`,
on every log the bridge ever wrote.

## Decision

A name is written only when the game answers with a name, and a number is not a
name.

The bridge takes the answer only when it is a non-empty string, keeps the first
name it was given, and writes that on every later write of the sidecar. The
track that answers `-1` therefore writes nothing, and the sidecar says the track
is unknown rather than saying something untrue.

The tool applies the same rule when it reads a sidecar: a value that is a number
is not a name, so `whose_car` and `which_track` answer None for it. A log from a
0.6.0 build, which is already on this machine, is therefore read as silent about
its track rather than as driven on track `-1`.

The bridge's version is 0.7.0, because the sidecar's content changed. The build
in the game and the build in the project are compared, and a stale build is
refused with the name of the zip to install: `dist/ac-telemetry-0.7.0.zip`.

## Consequences

- A sidecar says a name or nothing. Nothing means the tool says it cannot check
  that part of the session, which it already knows how to say, and which is
  true.
- A log already on disk from 0.6.0 keeps its `-1`, and the tool reads it as
  silence. Nothing on disk has to be repaired.
- The owner installs the build again. That is one drag onto Content Manager,
  and `acautotune telemetry` prints the version of the bridge it finds in the
  game, which is the way to confirm it took.
- What is still unknown: why this build answers `-1` for the track inside a
  running session. The car's name is available, so the session is loaded. Until
  that is measured, the tool says the track is unknown rather than guessing a
  way to ask.
