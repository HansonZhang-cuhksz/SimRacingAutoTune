# Running a live search

The exact steps to take the tool from "verified at the desk" to "certified on
the car". Written because the first live attempt failed on a step outside the
tool, and the next person to try should not have to rediscover it.

## Before anything: the session must be ours

Assetto Corsa resumes the last session it ran. On the machine this was written
for, that session is an **online server** (an F1 2026 mod at Miami), so
pressing Drive in the game's own menu joins multiplayer and fails with
`Failed to connect: handshake failed`. That session configuration lives in
`%USERPROFILE%\Documents\Assetto Corsa\cfg`, which this tool reads and never
writes (`R8`).

The file says it plainly. `cfg\race.ini` on this machine reads:

```ini
[RACE]
TRACK=miami_f1
CONFIG_TRACK=layout_f1_2026
MODEL=cadillac_ct5v_blackwing_c

[REMOTE]
ACTIVE=1
SERVER_IP=101.34.216.148
SERVER_PORT=9601
SERVER_NAME=Cadillac-JS
```

`[REMOTE] ACTIVE=1` is the line that makes Drive a server join rather than a
local session. Starting any local session through Content Manager rewrites
this file, which is why the tool leaves it to you rather than editing it.

So the session is started by hand, once:

1. Open Content Manager.
2. Car: **BMW Z4 GT3**. Track: **Magione**.
3. Mode: **Practice**. Four laps or more of fuel is enough; the autopilot
   drives.
4. Start it and wait until the car is in its pit box with the session running.

Verify it is the right session before continuing: `acautotune windows` should
show the game, and the in-game panel should read `PRACTICE` with the car at
Magione — not a server name and not a loading screen.

## Then the search

```powershell
conda run -n ACAutoTune python -m acautotune optimize `
  --car bmw_z4_gt3 --track magione `
  --parameters PRESSURE_LF,PRESSURE_RF,PRESSURE_LR,PRESSURE_RR `
  --laps 4 --evaluations 10 --envelope --wait 600
```

`--wait 600` is the session handover: the tool waits up to ten minutes for the
running session rather than starting one. Do not pass `--launch`; that is the
path that presses Drive, and Drive joins whatever session AC is set to resume.

What it does: measures the car as it stands, then spends the rest of the ten
stints on the pressures, one legal change at a time, four laps per stint. The
app inside the game changes the setup in the running session and restarts it
between stints, so nobody needs to touch the keyboard once it starts.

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
