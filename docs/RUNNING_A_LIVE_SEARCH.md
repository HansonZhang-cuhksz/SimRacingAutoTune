# Running a live search

The exact steps to take the tool from "verified at the desk" to "certified on
the car". Written because the first live attempt failed on three things
outside the tool's own tests, and the next person to try should not have to
rediscover them.

## The session is the tool's own

`--launch` starts the game and the session. Assetto Corsa opens whatever
`cfg\race.ini` describes, and the tool writes that file for the car and
track it was asked for, clears the `[REMOTE] ACTIVE` flag that would
otherwise join a server, and gives the file back byte-for-byte when the
process ends (`ADR-0063`).

Two shapes matter and both cost a live run before they were found:

```ini
TRACK=magione          not  TRACK = magione
```

The game's reader does not trim, so a space after the `=` makes the value a
track called ` magione`, and the session is refused with
`invalid race configuration` from `require_track`. The file is written in
the game's own form.

```ini
[REMOTE]
ACTIVE=0
```

With `ACTIVE=1` the file names a server — on this machine
`101.34.216.148:9601`, `Cadillac-JS` — and Drive joins multiplayer, which
fails with `Failed to connect: handshake failed`.

## Then the search

```powershell
conda run -n ACAutoTune python -m acautotune optimize `
  --car bmw_z4_gt3 --track magione `
  --parameters PRESSURE_LF,PRESSURE_RF,PRESSURE_LR,PRESSURE_RR `
  --laps 8 --evaluations 6 --envelope --launch
```

`--laps 8`, not 4: the measurement gate needs four steady laps, the first
lap of a stint is the run out of the pits and is not one of them, and a lap
the game does not count is another. A four-lap stint measured two steady
laps on this machine and the run stopped after driving it; a seven-lap stint
once produced three. Eight gives a lap of margin, and the command refuses
anything shorter than seven before it drives.

Evidence is written after **every** stint, marked `partial` while the run is
going, so a run that stops for any reason still leaves what it measured. An
unmeasurable stint is recorded and skipped rather than ending the run.

`--launch` starts the game and the session: the tool writes the game's
session file for this car and track, clears the multiplayer flag, starts
`acs.exe`, restarts the session between stints, and gives the session file
back when it ends. Nobody needs to touch the keyboard once it starts.

## What to check when it finishes

- `var/optimization/bmw_z4_gt3__magione.json` — the evidence. It names the
  car, the track, the driver (`project_reference_ai`) and the certificate.
- `setups\bmw_z4_gt3\magione\autotune-result.ini` — the setup the search
  recommends. It holds the incumbent, so load it to drive it.
- The certificate line. `best_measured` means the evidence was not dense
  enough to price the setups the run never drove; that is the honest answer
  and the next run's evidence is better for it. `certified_epsilon_optimal`
  means no setup in the searched domain is faster by more than the stated
  epsilon, at the stated confidence.

## Then, for a tighter claim

```powershell
conda run -n ACAutoTune python -m acautotune envelope `
  --car bmw_z4_gt3 --track magione `
  --parameters PRESSURE_LF,PRESSURE_RF,PRESSURE_LR,PRESSURE_RR
```

This prints the smallest epsilon that evidence can already certify, and writes
`var/envelopes/bmw_z4_gt3__magione.json`. Feeding that back with
`--sensitivity-file` is what a second run certifies from, before it has driven
anything.

## What is not covered yet

Twelve stored values on this car fall outside their declarations (four
cambers in tenths of a degree, eight fast-damper click indices beyond the
declaration's count). They are outside the search domain and the certificate
says so in its assumptions. Their stored unit is settled by the app's own
readback during a live session — `PLAN.md` question Q5.
