# ADR-0002 — A setup value's representation is declared per parameter, not per game

- Status: accepted
- Date: 2026-10-25
- Decided by: implementation, on evidence from the reference machine

## Context

The first design assumed that every setup value is a click index into a range the car declares, and that the physical value is always `MIN + index * STEP`. That is what the open-source reference implementation of these formats does, and it is right for some parameters and wrong for others.

The reference install carries real saved setups, so the assumption could be tested rather than believed. Comparing the car's own `setup.ini` declaration against the value the game wrote:

| Parameter | `SHOW_CLICKS` | MIN / MAX / STEP | Stored | Read as physical | Read as index |
|---|---|---|---|---|---|
| CT5V `PRESSURE_LF` | 0 | 10 / 40 / 1 | 23 | 23 psi cold, which lands on the car's own 30 psi ideal | 33 psi cold, roughly 40 hot |
| Z4 GT3 `SPRING_RATE_LF` | 0 | 150 / 240 / 10 | 170 | 170 N/mm, on the step grid | 1850 N/mm |
| Z4 GT3 `ARB_FRONT` | 2 | 19000 / 154000 / 9000 | 4 | 4 N/m, which is not a stiffness | 55 000 N/m |
| Z4 GT3 `ROD_LENGTH_LF` | 2 | -100 / 300 / 10 | 16 | 16, off the step grid | 60, on the grid |

The game displays the value it stores, so a parameter shown as a click count cannot be holding a physical value, and a parameter shown as a physical value cannot be holding an index.

## Decision

The representation is a property of the individual parameter, read from the car's own `setup.ini`:

- `SHOW_CLICKS = 0` -- the stored value is the physical value.
- any other `SHOW_CLICKS` -- the stored value is a click index, and the physical value is `MIN + index * STEP`.

`SetupParameter` in `acautotune.ac.cars` carries this and converts in both directions. A value is legal when a physical parameter lies inside `[MIN, MAX]` and an index parameter is a whole number of clicks inside the range.

The car's own files are the only authority on the parameter vocabulary as well. One car declares `[GEARS]`, another `[GEAR_1]`..`[GEAR_6]` with `[FINAL_GEAR_RATIO]`, another `[DIFF_PRELOAD]`. No hardcoded parameter list is allowed in the codebase.

## Rationale

The earlier assumption came from the open-source reference implementation, which reads a fixed subset of keys. It is correct for the parameters that implementation covers and wrong for the rest. Building on it would have produced a tool that silently mis-set about half the parameters on every car -- and, worse, one that did so without any error.

The per-parameter rule is now requirement R1 in `AGENTS.md`, with validation as R2.

## Consequences

- `SetupParameter` has to travel with every value: the optimizer's search space is over *stored* values, and converting to and from physical units is an explicit step rather than an assumption.
- The tool needs the car's `setup.ini` before it can write anything. That file is available for every car with physics, because it lives inside `data.acd`, which the tool can now decode.
- The `arb_front: 109000` style failure remains possible, and the range check is what catches it.

## Alternatives considered

- Store physical values everywhere and convert on write: rejected, because a click-index parameter with a physical value in the file is the exact failure mode that produced the community's broken setups.
- Hardcode one parameter list for all cars: rejected, the vocabulary differs per car.
- Read the parameter list from a community-maintained table: rejected, the car's own file is authoritative and covers mods.
