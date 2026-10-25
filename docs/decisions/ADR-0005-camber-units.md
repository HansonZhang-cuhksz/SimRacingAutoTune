# ADR-0005 — The alignment values in a setup file are in a finer unit than the declaration

- Status: **open** -- the write path does not yet apply the scale, and the rule is not yet derived from the car's own files
- Date: 2026-10-25
- Decided by: implementation, on evidence from the reference machine

## Context

The tool reads a setup file and shows each adjustment in physical units, using the range the car declares in its own `setup.ini` (`ADR-0002`). That works for every adjustment of the reference car except one.

The BMW Z4 GT3 declares:

```
[CAMBER_LF]
SHOW_CLICKS=0
MIN=-5			;radiants
MAX=-0.5
STEP=1
```

and its saved setup holds `VALUE=-27`. The value is outside the declared range, and so are the three other alignment values: `CAMBER_RF=-27`, `CAMBER_LR=-13`, `CAMBER_RR=-13`. Every other adjustment of that car -- pressures, springs, rod lengths, anti-roll bars, packer ranges, wings, diff, brake bias -- sits inside its declared range.

Three independent sources say the car is not running 27 degrees of camber:

| Source | Says |
|---|---|
| the car's own `suspensions.ini` | `STATIC_CAMBER=-2.8` at the front, `-1.4` at the rear, in degrees |
| the game's telemetry for a session on this car | the camber channel averages −2.84 at the front and −1.62 / −1.84 at the rear |
| the setup file | −27 at the front and −13 at the rear |

The three agree only if the file holds tenths of a degree: −27 is −2.7°, and −13 is −1.3°, both just off the car's own static camber of −2.8° and −1.4°.

The same holds for every GT3 on this machine, whose setups all hold camber values between −10 and −34:

| Car | `CAMBER_LF` in the file | `CAMBER_LR` in the file |
|---|---|---|
| BMW Z4 GT3 | −27 | −13 |
| Corvette C7R | −32 | −27 |
| Nissan GTR GT3 | −28 | −10 |
| Mercedes SLS GT3 | −34 | −13 |

All 98 cars with physics declare their camber in degrees, so the mismatch is in the format, not in one car.

The toe is not affected: `TOE_OUT_LR` declares `MIN=-50 MAX=150 STEP=10` with `SHOW_CLICKS=2`, and index 6 is the file's own value, which is −50 + 6 × 10 = 10 in the declared unit of a hundredth of a degree, or 0.10°. The telemetry's rear wheels hold 0.076° and 0.086° with opposite signs, which matches.

## Decision so far

- The unit of a stored value is not always the unit of the declared range, and the declaration cannot be trusted to say which. The declaration is the authority on the *range*, and the setup file is the authority on the *scale*.
- A value that falls outside the range the car declares is reported by the `setups` command, with the range beside it. A value the car declares nowhere is a setup the game may not accept, and that is worth saying out loud.
- **The write path does not yet apply the scale.** Writing a camber is refused today rather than written in a guessed unit, because a wrong camber is a worse outcome than no prescription at all.

## What is still open

The scale is observable in a saved setup but is not written down anywhere the tool can read, and the declaration cannot be used to derive it:

- The Z4's camber declaration has 4.5 steps between its minimum and its maximum, which is not a whole number, so the units of the range and of the step are not the same either. The Audi Sport Quattro declares a camber step of 0.1°, which *is* a whole number of steps and so passes that test while almost certainly needing the same factor of ten.
- The car's own `suspensions.ini` states the static camber in degrees, the same unit as the declaration, so it gives the reference value but not the scale.

The rule that is being looked for has to be derivable from the car's own files, because `ADR-0002` and requirement R11 make those the authority and forbid a list of parameter names written for one car. Three candidates, in order of preference:

1. **A scale declared by the car.** The game may carry the factor somewhere the tool does not read yet -- `car.ini`, `suspensions.ini`, or a key in `setup.ini` that has not been looked at.
2. **A scale learned from the car's own saved setups.** The tool reads setup files for the car anyway; a stored value outside the declared range that comes inside it when divided by ten identifies the parameter and the factor. This is a calibration from the car's own data rather than a hardcoded name, but it is only as good as the setup it learns from, and a setup copied from the internet is exactly what R2 is about.
3. **A named rule for the alignment group**, which is a rule about a group of parameters rather than a list of them, but is still written by a human rather than read from the car.

Until one of them is settled, the tool reports the discrepancy and refuses to write the value.

## Consequences

- The tool cannot yet prescribe an alignment change on these cars. That is the one part of the mechanic's work it is currently unable to do, and it is the part the next phase needs.
- The physical reading of a camber in the `setups` command is wrong by a factor of ten until the scale is applied. The stored value is shown as well, so the stored number -- which is what the game reads -- is always visible.
- The setup tests no longer assert particular values. The driver changes the setup between sessions, which is what the tool is for, and a test that asserted a particular anti-roll mark broke the moment the driver applied the prescription it had been given.
