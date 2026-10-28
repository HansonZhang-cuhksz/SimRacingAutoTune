# ADR-0023 — The ride height's unit is derived from the car's own files

- Status: accepted
- Date: 2026-10-28
- Decided by: the Z4 GT3's own two files, read against the setup the driver saved

## Context

The aero tables the cars declare say how much of a wing's force the ride
height takes away, and the height those tables are written against is in
metres: the Z4 GT3's diffuser table runs from 0.035 m to 0.155 m. A ride
height change is therefore priceable in the time layer.

What the setup gives is not a height. It gives a rod length, in a unit it
never names. The Z4 GT3 declares `ROD_LENGTH_LR` with `MIN=-200`, `MAX=300`
and `STEP=10`, and the driver's saved setup holds 40 marks, which is 200 in
the declared units. Nothing on disk says whether 200 is millimetres,
tenths of a millimetre, or something else.

Two wrong answers were available and both were caught:

- taking the stored number as metres, which prices a one-mark change as a
  ten-metre drop of the car and reported 0.659 s a lap for it;
- taking the number as millimetres, which prices a one-mark change as 10 mm
  and overstates it tenfold.

## Decision

The unit is derived from the car's own files, and it is only accepted when
the car's own numbers make it unambiguous.

The car declares the rod length it is assembled at in its suspension file,
in metres: 0.006 m at the front and 0.020 m at the rear. The game's default
setup reproduces that value, so the ratio between the declared rod length
and the setup's own number is the unit. On the Z4 GT3 that ratio is 1e-4 on
all four corners: 0.006 over 60, and 0.020 over 200.

Two conditions make it a derivation rather than a guess, and the tool
refuses when either fails:

1. the ratio must be a whole power of ten, because that is how the game
   writes its units; and
2. at least two corners the car declares must agree on the same ratio.

The second is there because one corner is a coincidence: a driver who set
one corner, or a car assembled away from its default, gives the same
reading. Two corners landing on the same power of ten is what makes it a
unit. An axle the car declares at zero is left out rather than counted,
because a zero says the car has not stated a rod length there.

A car whose corners disagree has either been set up away from its default
or does not work this way, and neither case gives a unit. The tool then says
the unit is not settled and prices nothing, which is the same rule the
camber follows (`ADR-0005`).

## Consequences

- One mark of the Z4 GT3's ride height is 1 mm, because a mark is ten units
  and a unit is a tenth of a millimetre. Lowering the rear by one mark gains
  0.001 s a lap here, and raising it by one mark costs 0.001 s; across the
  range, fourteen marks down is worth 0.017 s and ten marks up costs 0.011 s.
- The two directions are not the same price, because the diffuser's table is
  not a straight line. That is the model behaving as the car's own data says.
- The derivation is falsifiable and will be falsified or confirmed by the
  first stint that changes a ride height: the height the log then carries
  has to move by the amount the scale predicts. If it does not, the scale is
  wrong and this record says so.
- A car whose saved setup is not at its default will not give a unit, and
  its ride height will not be priced until a measured stint settles it. That
  is the intended behaviour: a scale guessed from one car's file would put
  the wrong height on the next.
