# ADR-0070 — Every tuning loop judges by the car's dynamics, and every real run restores the reduced display

## Context

`ADR-0066` taught the global optimizer (`optimize`) to steer its proposals from
the rule book and to judge a change by whether the predicted dynamic signature
appeared before consulting the stopwatch. The agentic tuning run (`agent`,
`ADR-0068`) and its tool tunnel (`agent/tools.py`) did less than that:

1. `Toolkit._measure` returned the lap times and the high-level symptom list,
   leaving out the physical measurements that explain why the car did what it
   did: the understeer ratios in entry, mid-corner and exit, per-corner
   balance, roll share, braking share and slip, power rear slip, tyre
   temperature spread and middle excess, hot tyre pressures against the
   compound's target, ride height, rake, dive, squat, bottoming, damper
   velocity band shares, tyre grip, and the rule book's own indication.
2. `agent/autotune.py` (`StintRecord.beats` and `_judge`) compared stints by
   mean lap time and only checked symptom counts on an exact tie. A change that
   worsened the car's dynamic behaviour on a lucky lap would be kept, and a
   change that improved the car's dynamic behaviour while the lap time stayed
   inside the session's scatter would be put back.
3. In `cmd_optimize`, `judge(before, after)` looked up `predicted[after]`
   (the signature predicted by `after` for the stint following `after`) rather
   than the signature predicted by `before` for the transition `before ->
   after`, and `DiagnosisGuidedPredictor` compared candidate moves against the
   initial baseline setup even after the incumbent had moved on.
4. `ADR-0069` introduced `ReducedDisplay` (`reference/display.py`) to run the
   game windowed at `640x360` with minimal rendering quality while keeping the
   owner's framerate limit when measuring car physics. However, several real-run
   paths (`cmd_drive`, `cmd_tune`, `cmd_sweep`, `_drive_and_measure_again`, and
   `web/worker.py`) either started the game without reducing the display or
   ended without restoring `cfg/video.ini` in `finally:` and `atexit`.

## Decision

Two requirements are added to `AGENTS.md` (`R16` and `R17`) and applied across
every tuning and driving path.

**Every tuning loop measures and judges by the car's dynamics (`R16`).**

- `Toolkit._measure` returns the full dynamic profile of the stint (`dynamics`:
  overall and corner-phase understeer ratios, per-corner balance, front and
  rear roll share, braking share and slip, power rear slip, tyre temperature
  spread and middle excess, hot tyre pressures and the compound's ideal
  pressure, ride height, rake, braking dive, traction squat, bottoming events,
  damper band shares, tyre grip, and chassis events), alongside the rule book's
  indication (`rule_book`) for the car's current setup.
- When a change is measured against the reference stint, `Toolkit` checks the
  change against the rule book's signature for the reference stint's diagnosed
  symptoms (and against the primary dynamic measure of the reference stint's
  strongest actionable symptom) with `verify`, and checks the steady-lap pace
  with `compare`. The resulting `behavior_check` is included in the stint's
  measurement.
- `StintRecord` and `_judge` in `agent/autotune.py` judge a stint by
  `behavior_check` first:
  - A change whose dynamic behaviour was falsified (moved the wrong way past
    the session's own scatter) is refused and put back, regardless of raw lap
    time.
  - A change whose dynamic behaviour was confirmed (moved as predicted past the
    session's own scatter) without a statistically significant pace loss is
    kept, even when the raw lap time has not yet dropped.
  - When the dynamic measures are within the session's scatter (`unclear`), the
    mean steady lap time, symptom count, balance distance from neutral, and
    best lap time decide.
- In `cmd_optimize` and `DiagnosisGuidedPredictor`, each transition `before ->
  after` is judged against the signature predicted from `before` (and against
  the rule-book hypothesis for that transition), and `DiagnosisGuidedPredictor`
  evaluates candidate moves relative to the setup point the indication was
  made from.

**Every real run uses the reduced display and restores `cfg/video.ini` byte for
byte afterwards (`R17`).**

- `_reduce_the_display` registers `atexit.register(_give_the_display_back)` and
  is idempotent while active.
- `cmd_drive`, `cmd_tune`, `cmd_sweep`, `cmd_optimize`, `cmd_agent`,
  `cmd_chat`, `_drive_and_measure_again`, and `web/worker.py` all use the same
  launch and cleanup discipline: reduce `cfg/video.ini` before the game runs,
  keep the owner's framerate limit whenever car physics and telemetry are
  measured, and restore `cfg/video.ini` and `cfg/race.ini` byte for byte in
  `finally:`.

## Consequences

- Both the model and the program's incumbent judge act on the car's measured
  dynamics — corner-phase slip ratios, roll, braking, thermal state, pressures,
  ride height, and damper bands — with lap time as the scoreboard when the
  dynamic measures are inside the session's scatter.
- Every real run, in testing or after deployment, runs the game windowed at
  minimal resolution and quality and leaves the owner's `cfg/video.ini` and
  `cfg/race.ini` byte for byte as they were found.
