# ADR-0073 — Disallow auto tuning to change tyre compound

## Context

Assetto Corsa cars offer different tyre compounds (e.g. SuperSoft, Soft, Medium, Hard, Intermediate, Wet) defined in `tyres.ini`. Each compound has different grip coefficients, wear rates, and thermal operating windows.

In lap-time optimization and automated tuning:
1. Naturally, softer tyre compounds have higher friction coefficients and produce faster lap times on fresh rubber.
2. An optimizer given freedom to adjust tyre compound will always migrate towards the softest compound, regardless of stint length, ambient track temperature, or race regulations.
3. In motorsport engineering, tyre compound is an operational scenario decision (prescribed by race strategy, stint length, temperature, and sporting regulations), not a chassis setup parameter.
4. Auto-tuning should optimize the car's dynamic balance, suspension, alignment, and tyre pressures for the specific compound chosen for the scenario, rather than trivializing lap-time improvements by swapping compounds.

## Decision

1. **Exclude tyre compounds from search spaces**:
   In `SearchSpace.from_car` (`src/acautotune/optimization/search.py`), tyre compound parameters (`TYRES` or any key containing `COMPOUND`) are explicitly prohibited. If explicitly requested in `keys`, `SearchSpaceError` is raised with a clear explanatory message. In whole-car searches, compound keys are filtered out.
2. **Exclude tyre compound from automated first-stage domains**:
   In `_first_stage_domain` (`src/acautotune/web/worker.py`), candidate parameters exclude `TYRES`.
3. **Disallow tyre compound sweeps**:
   In `cmd_sweep` (`src/acautotune/cli.py`), sweeping `TYRES` or compound keys is refused.
4. **Disallow agent automated compound changes**:
   In `Toolkit.set_parameter` (`src/acautotune/agent/tools.py`), requests to modify `TYRES` or compound are refused.
5. **Preserve user compound selection in profile setups**:
   The user remains able to select the desired tyre compound in their profile manually in the web UI. Auto-tuning runs preserve the chosen compound byte-for-byte in the resulting tuned setup.
6. **Display compound names in UI**:
   In the web parameter inspector, `TYRES` shows human-readable compound names (e.g. Soft, Medium, Hard) rather than only raw numeric indices.

## Consequences

- Automated tuning loops, global optimization, sweeps, and agent prescriptions will never alter the tyre compound.
- Optimization results measure genuine chassis and pressure gains under the exact tyre compound selected by the driver for that scenario.
- User-selected compounds in starting profiles are preserved throughout tuning.
