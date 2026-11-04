# ADR-0075 — Default Stint Length to 4 Laps and 3 Steady Laps

## Context

Running automated setup optimization stints with 8 laps per evaluation required substantial real-world driving time (typically 10–12 minutes per stint). To explore multiple candidate parameters across tuning stages, shorter stints are needed to accelerate the feedback loop.

In Assetto Corsa stints:
1. The first lap of an initial stint is the pit exit lap (`game_lap_number == 1`), which includes the pit lane speed limiter and run-up, and is therefore excluded from steady racing laps.
2. Subsequent stints continue the running session without restarting, meaning all driven laps are at racing speed.
3. A 4-lap stint produces 3 steady racing laps on the opening stint (laps 2, 3, 4) and 3 to 4 steady laps on subsequent stints.
4. Three steady racing laps provide sufficient data for sample mean and standard error calculations in `measurement_from_session` (`src/acautotune/optimization/telemetry.py`).

## Decision

1. **Set default stint length to 4 laps**:
   - In `src/acautotune/cli.py`, updated `--laps` default from 8 to 4 in `cmd_optimize`, and `LEAST_LAPS_PER_STINT = 4`.
   - In `src/acautotune/web/page.html`, updated the default request payload to `laps: 4` and updated the UI label to `4 laps per stint`.
   - In `src/acautotune/web/worker.py`, updated default `laps` from 8 to 4.
   - In `src/acautotune/agent/tools.py`, updated default stint laps from 8 to 4.
2. **Align steady lap threshold**:
   - In `src/acautotune/optimization/telemetry.py`, set `MIN_STEADY_LAPS = 3`, allowing 4-lap stints (which yield 3 steady laps after pit exit) to pass statistical evidence gates.

## Consequences

- Search time per evaluation is cut roughly in half.
- Full end-to-end multi-stage optimization runs complete substantially faster while retaining statistical significance checks.
