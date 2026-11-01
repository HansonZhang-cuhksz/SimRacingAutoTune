# ADR-0065 — The axle is one axis, where the fitted car says it is

## Context

The owner read a live run's output and saw what the code had hidden: the
search spent one stint lowering the front-left pressure and the next lowering
the front-right. His objection was the requirement itself — a tool that
claims to search with the premise of racing knowledge cannot treat the two
front pressures as independent, because they are not: one setting covers both
front corners, and the same for the rears, the springs and the dampers. The
sweep already knew this, and moves both corners of an axle together for
exactly that reason. The search did not, and was spending stints exploring a
car the premise rules out — one soft front corner, one stiff — and a grid
four times larger than the question it was asked.

The fix is not a hardcoded list of parameter names, which R11 forbids. It is
the premise stated once, in the tuning order's own terms, and verified
against the fitted car before it is used.

## Decision

On the stages where a corner's setting is the axle's setting — pressures,
springs and dampers, stages 1, 2 and 4 of the hard tuning order — the two
corners of an axle are **one axis**, named `FAMILY_FRONT` or `FAMILY_REAR`
from the car's own corner names (`corner_sibling` already knows which corner
pairs with which). Alignment stays per corner: a car can run different
cambers left and right, and the premise says nothing about them. Aero has no
corner siblings, so nothing changes there.

The group forms only where the premise actually holds, all checked against
the car's own files:

* both corners are in the domain;
* the declarations match between the corners;
* the fitted values match between the corners.

A car whose front corners are set differently — measured on this machine,
the saved setup held one front at 20 psi and the other at 16 after an
aborted run — keeps that axle per-corner rather than guessing which corner
the group should follow. The premise is verified, not assumed; a refusal
here would be wrong too, because the asymmetric car is a real car, just not
one the premise covers.

One axis reaching the game still writes one parameter at a time, so a group
change is asked as two asks — both corners, in order, before the stint that
measures them. That is one setting moved, in the only representation the
game accepts.

## Consequences

- The pressure question shrinks from 34⁴ = 1 336 336 setups to 34² = 1 156
  once the fronts agree — a grid a handful of stints can cover, and the
  difference between a search that needs an evening and one that needs an
  afternoon.
- Exploration stops proposing the asymmetric cars the premise rules out,
  which the coverage phase was previously willing to spend stints measuring.
- The envelope, the bounds and the certificate name the groups, so a
  sensitivity for `PRESSURE_FRONT` is read as what it is: the worth of one
  front-axle setting.
- The sweep and the search now agree on what one adjustment is, which they
  did not before this change.
