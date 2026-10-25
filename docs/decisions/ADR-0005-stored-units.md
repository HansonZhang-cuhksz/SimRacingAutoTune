# ADR-0005 — Some stored values are in a finer unit than the declaration says

- Status: **open** -- the write path does not yet apply the scale, and the rule is not yet derived from the car's own files
- Date: 2026-10-25
- Decided by: implementation, on evidence from the reference machine

## Context

The tool reads a setup file and shows each adjustment in physical units, using the range the car declares in its own `setup.ini` (`ADR-0002`). That works for most adjustments of the reference car. It does not work for all of them, and the ones where it does not work are not the ones the declaration would lead you to expect.

The BMW Z4 GT3's saved setup, read against the car's own declaration, gives:

| Parameter | Declared | Stored | Where it sits |
|---|---|---|---|
| `PRESSURE_LF` | 15…48, physical | 16 | inside |
| `SPRING_RATE_LF` | 150…240 step 10, physical | 170 | inside |
| `ROD_LENGTH_LF` | −100…300 step 10, clicks | 16 | inside, index 16 of 41 |
| `ARB_FRONT` | 19000…154000 step 9000, clicks | 1 | inside, index 1 of 16 |
| `PACKER_RANGE_LF` | 30…50, physical | 45 | inside |
| `DAMP_BUMP_LF` | 10600…25000 step 1200, clicks | 9 | inside, index 9 of 13 |
| `DAMP_FAST_BUMP_LF` | 3800…8600 step 400, clicks | 10 | inside, index 10 of 13 |
| `TOE_OUT_LR` | −50…150 step 10, clicks | 6 | inside, index 6 of 21 |
| `WING_1` | 0…2 step 2, clicks | 1 | inside |
| `CAMBER_LF` | −5…−0.5 step 1, physical | −27 | **outside** |
| `CAMBER_LR` | −3…0.5 step 1, physical | −13 | **outside** |
| `DAMP_FAST_REBOUND_LF` | 4484…6200 step 143, clicks | 38 | **outside**, index 38 of 13 |
| `DAMP_FAST_BUMP_LR` | 3700…6100 step 175, clicks | 22 | **outside**, index 22 of 15 |
| `ENGINE_LIMITER` | 96…100 step 1, clicks | 100 | **outside**, index 100 of 5 |

The pattern is not random. Two of these groups are settled beyond doubt, and one is not.

**The camber is stored in tenths of a degree.** Three independent sources agree:

| Source | Says |
|---|---|
| the car's own `suspensions.ini` | `STATIC_CAMBER=-2.8` at the front, `-1.4` at the rear, in degrees |
| the game's telemetry for a session on this car | the camber channel averages −2.84 at the front and −1.62 / −1.84 at the rear |
| the setup file | −27 at the front and −13 at the rear |

The three agree only if the file holds tenths of a degree: −27 is −2.7° and −13 is −1.3°, both just off the car's own static camber of −2.8° and −1.4°. Every GT3 on this machine does it — `CAMBER_LF` of −27, −32, −28 and −34 on the Z4, the C7R, the GTR and the SLS — and all 98 cars with physics declare their camber in degrees, so the mismatch is in the format and not in one car.

**The engine limiter is stored as its physical value**, 100 for 100 %, even though the declaration says it is a click index over five positions. There is no reading of that declaration that makes 100 an index of a 96…100 range.

**The fast dampers are not settled.** The stored indices are far beyond the declared number of positions, and a unit ten times finer would bring them inside: for `DAMP_FAST_REBOUND_LF`, index 38 on a grid of 120 positions across the declared 4484…6200 gives 991.8 N/m in the declared unit, which is the same figure the tool computes today by reading the stored value as an index. Whether the true damping is 9918 or 991.8 N/m has not been established, because no channel in the log reports a damper's force.

## Decision so far

- The unit of a stored value is not always the unit of the declared range, and the declaration cannot be trusted to say which. The declaration is the authority on the *range*, and the setup file and the telemetry are the authority on the *scale*.
- A value that falls outside the range the car declares is reported by the `setups` command, with the range beside it. It is reported as what it is -- a fact about the two files -- and not as a verdict on the setup, because for two of the three groups above the setup is what the game is running with.
- **The write path does not yet apply the scale.** Writing one of these parameters is refused today rather than written in a guessed unit, because a wrong value is a worse outcome than no prescription at all.

## What is still open

The scale is observable in a saved setup but is not written down anywhere the tool can read, and the declaration cannot be used to derive it:

- The Z4's camber declaration has 4.5 steps between its minimum and its maximum, which is not a whole number, so the units of the range and of the step are not the same either. The Audi Sport Quattro declares a camber step of 0.1°, which *is* a whole number of steps and so passes that test while almost certainly needing the same factor of ten.
- The car's own `suspensions.ini` states the static camber in degrees, the same unit as the declaration, so it gives the reference value but not the scale.

The rule that is being looked for has to be derivable from the car's own files, because `ADR-0002` and requirement R11 make those the authority and forbid a list of parameter names written for one car. Three candidates, in order of preference:

1. **A scale declared by the car.** The game may carry the factor somewhere the tool does not read yet -- `car.ini`, `suspensions.ini`, or a key in `setup.ini` that has not been looked at.
2. **A scale learned from the car's own saved setups.** The tool reads setup files for the car anyway; a stored value outside the declared range that comes inside it when divided by ten identifies the parameter and the factor. This is a calibration from the car's own data rather than a hardcoded name, but it is only as good as the setup it learns from, and a setup copied from the internet is exactly what R2 is about.
3. **A named rule for a group of parameters**, which is a rule about a group rather than a list of them, but is still written by a human rather than read from the car.

Until one of them is settled, the tool reports the discrepancy and refuses to write the value.

## Consequences

- The tool cannot yet prescribe a change to one of these parameters. That is the part of the mechanic's work it is currently unable to do, and it is the part the next phase needs.
- The physical reading in the `setups` command is wrong for the affected parameters. The stored value is shown beside it, so the number the game reads is always visible.
- The setup tests no longer assert particular values. The driver changes the setup between sessions, which is what the tool is for, and a test that asserted a particular anti-roll mark broke the moment the driver applied the prescription it had been given.
