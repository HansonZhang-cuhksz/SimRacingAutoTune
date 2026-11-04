# ADR-0078 — Fix fuel parameter and unbind tyre pressures

## Context

1. **Fuel load is session strategy**:
   Fuel level (`FUEL`) defines stint length and race strategy. Allowing an automated optimizer to tune fuel quantity trivializes lap time reduction by reducing vehicle mass, violating Rule R16 (tuning and judging car dynamics over scoreboard) and compromising session fuel requirements.
2. **Track asymmetry and tyre pressures**:
   Most race tracks have a strong corner direction bias (clockwise vs counter-clockwise, or dominant high-speed corners in one direction). Tyres on the outside of dominant turns experience greater lateral work, friction, and heat buildup.
3. **Per-corner cold tyre pressures**:
   Achieving optimal hot operating tyre pressures and contact patch temperatures across all four corners often requires asymmetric cold pressure settings between the left and right sides of the vehicle.
4. **Previous axle coupling**:
   Previously, Stage 1 (pressures) was grouped into axle pairs (`PRESSURE_FRONT`, `PRESSURE_REAR`) along with springs (Stage 2) and dampers (Stage 4) in `SearchSpace.from_car` (`coupled_stages = frozenset({1, 2, 4})`), and sweeps automatically mirrored tyre pressure changes to the opposite corner. This prevented asymmetric tyre pressure optimization.

## Decision

1. **Fix and disallow tuning of `FUEL`**:
   - In `SearchSpace.from_car` (`src/acautotune/optimization/search.py`), `FUEL` is filtered from auto-tuning axes and raises a `SearchSpaceError` if explicitly requested.
   - In `_first_stage_domain` (`src/acautotune/web/worker.py`), `FUEL` is excluded from candidate parameters.
   - In `cmd_sweep` (`src/acautotune/cli.py`), sweeping `FUEL` is refused with error code 2.
   - In `Toolkit.set_parameter` and `Toolkit.restore` (`src/acautotune/agent/tools.py`), changing or restoring `FUEL` is refused.
   - The car's fitted/starting setup fuel load is preserved byte-for-byte in written setups.
2. **Unbind left and right tyre pressures**:
   - In `SearchSpace.from_car` (`src/acautotune/optimization/search.py`), Stage 1 is removed from `coupled_stages`, changing it to `frozenset({2, 4})`. Each corner's tyre pressure (`PRESSURE_LF`, `PRESSURE_RF`, `PRESSURE_LR`, `PRESSURE_RR`) remains an independent parameter axis.
   - In `cmd_sweep` (`src/acautotune/cli.py`) and worker single-parameter sweep (`src/acautotune/web/worker.py`), parameters starting with `PRESSURE_` do not mirror changes to their axle sibling corner.
   - Suspension springs (Stage 2) and dampers (Stage 4) remain coupled by axle where declarations and fitted values match, preserving roll and heave balance coupling discipline.

## Consequences

- Automated tuning loops, global search, and agent tools will not modify fuel quantity.
- The optimizer can independently adjust left and right tyre pressures to achieve balanced tyre temperatures and hot pressures on circuits with directional bias.
- Setup profiles retain complete driver control over fuel load.
