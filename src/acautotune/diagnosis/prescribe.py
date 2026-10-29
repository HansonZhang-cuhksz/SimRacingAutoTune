"""Turning a rule's candidate into one change in one car's setup.

A rule says something like "ARB_FRONT, softer, one". That is a
mechanic's sentence, not a value: which way "softer" moves the stored
number depends on the parameter and on the car, and how far it moves
depends on whether the car stores a mark or a number.

The direction is taken from the car's own declaration rather than from a
list of parameter names, because the set of adjustments differs from car
to car and a list written for one car is wrong for the next:

* ``softer`` and ``lower`` move the value toward the declared minimum,
  ``stiffer`` and ``higher`` toward the declared maximum;
* ``more`` and ``less`` are about the magnitude of the quantity, and the
  declared range says which end of it is the bigger one. A camber range of
  −5…−0.5 degrees is entirely negative, so "more camber" is toward the
  minimum, which is the more negative value.

The amount is in the parameter's own unit: a click-index parameter stores
a mark and the amount counts marks, a physical parameter stores a number
and the amount is in the declared unit.

Two things are refused rather than guessed. A value that falls outside
the range the car declares means the tool does not know what unit that
parameter is stored in, and a change it cannot write in the right unit is
worse than no change at all. And a candidate for an adjustment the car
does not have is not a candidate for this car.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from ..ac.cars import CarSpec, SetupParameter, corner_sibling, pressure_floor
from ..ac.setups import SetupValues
from .rules import Candidate, Rule


@dataclass(frozen=True)
class Change:
    """One setup change, resolved for one car.

    `sibling` is the other corner of the same axle, when the parameter is
    one corner of a symmetric pair. It is part of the same change: a
    mechanic who softens the front springs softens both of them, and a car
    with one soft front spring and one stiff is a car that pulls.
    """

    parameter: str
    direction: str
    before_stored: float
    after_stored: float
    amount: float
    expected: str
    counter_effect: str
    note: str = ""
    sibling: tuple[str, float, float] | None = None

    @property
    def keys(self) -> tuple[str, ...]:
        """Every setup key this change touches."""
        if self.sibling is None:
            return (self.parameter,)
        return (self.parameter, self.sibling[0])


@dataclass(frozen=True)
class Resolution:
    """What became of one candidate."""

    candidate: Candidate
    change: Change | None = None
    reason: str = ""

    @property
    def made(self) -> bool:
        return self.change is not None


#: The families of adjustment, and what each of them is expected to move.
#:
#: The names are prefixes because that is the vocabulary every car agrees
#: on, and the measures are the ones the telemetry can see.
FAMILIES: tuple[tuple[str, str], ...] = (
    ("PRESSURE", "the balance"),
    ("SPRING_RATE", "the balance and how much the car rolls"),
    ("ROD_LENGTH", "the balance and how often the suspension is at the bottom of its travel"),
    ("ARB", "the balance and how much the car rolls"),
    ("DAMP", "the balance and how the axle settles"),
    ("CAMBER", "the balance"),
    ("TOE_OUT", "the balance"),
    ("WING", "the balance"),
)


def watched(change: Change) -> str:
    """What the tool will look at to see whether the change did what it should."""
    for prefix, description in FAMILIES:
        if change.parameter.startswith(prefix):
            return description
    return "the balance"


def direction_of(verb: str) -> int:
    """Which way the stored value has to move for this verb: +1 or -1.

    The rule's own vocabulary decides it, so a rule that says the camber goes
    "more" and a rule that says the spring goes "softer" are both read against
    the range the car declares, and a verification can ask which way a change
    actually went in the same words the rule used.

    The stored value always counts up with the quantity, in both
    representations: a physical parameter stores the quantity itself, and a
    click index is read as `MIN + index * STEP` with a positive step. So
    "more" is up and "less" is down, and there is nothing to work out.

    This used to compare the two ends of the range and take the larger
    magnitude for the bigger end, which is not what a range says. On the M3 E30
    the front toe runs from -70 to 20, so the low end has the larger magnitude
    and the tool moved toe *up* when the rule asked for less -- and described
    the change as "less", so nothing in the output said it had gone the wrong
    way. It was found by asking the same rule for the same change on two cars
    and comparing what came out.
    """
    if verb in ("softer", "lower"):
        return -1
    if verb in ("stiffer", "higher"):
        return 1
    if verb == "more":
        return 1
    return -1


def _snap_physical(
    parameter: SetupParameter, current: float, target: float, direction: int
) -> float | None:
    """The value on the declared grid the change lands on.

    The game's own slider moves in whole steps, so a change that asks for
    less than a step still moves one step, in the direction asked for. It
    never lands back where it started: a change that changes nothing is
    not a change.
    """
    if parameter.step <= 0:
        return None
    current_index = (current - parameter.minimum) / parameter.step
    index = round((target - parameter.minimum) / parameter.step)
    if direction > 0 and index <= current_index:
        index = math.floor(current_index) + 1
    elif direction < 0 and index >= current_index:
        index = math.ceil(current_index) - 1
    value = parameter.minimum + index * parameter.step
    if not parameter.physical_is_legal(value):
        return None
    return value


def _snap_clicks(parameter: SetupParameter, current: float, steps: float) -> float | None:
    """The click index the change lands on."""
    target = current + steps
    if target < 0:
        return None
    index = math.floor(target + 0.5)
    if index >= parameter.click_count:
        return None
    return float(index)


def _pressure_floor(spec: CarSpec, key: str) -> float | None:
    """The cold pressure the car is set up with, for that axle.

    The rule is the car's own, and it lives with the car: the writer refuses to
    write a cold pressure below it as well, so that no route can get around it.
    """
    return pressure_floor(spec, key)


def _target(
    parameter: SetupParameter,
    current: float,
    direction: int,
    amount: float,
    amount_unit: str,
) -> float | None:
    """The stored value a change lands on, or None when it cannot land."""
    if parameter.stores_click_index:
        if amount_unit == "physical":
            if parameter.step <= 0:
                return None
            steps = amount / parameter.step
        else:
            steps = amount
        if abs(steps) < 1.0:
            steps = math.copysign(1.0, steps)
        return _snap_clicks(parameter, current, direction * steps)
    return _snap_physical(parameter, current, current + direction * amount, direction)


def resolve(
    spec: CarSpec,
    setup: SetupValues,
    candidate: Candidate,
    measured: dict[str, float] | None = None,
) -> Resolution:
    """Turn one candidate into one change, or say why it cannot be made.

    `measured` is what a sweep found fastest for an adjustment on this car at
    this track, in the car's physical units. Where the candidate is about one
    of those adjustments, the change goes to that value: a sweep held
    everything else still, so it is a measurement of this car here, and a
    measurement beats a rule of thumb.
    """
    parameter = spec.parameters.get(candidate.parameter.upper())
    if parameter is None:
        return Resolution(
            candidate=candidate,
            reason=f"{spec.car_id} does not have {candidate.parameter}",
        )

    current = setup.get(parameter.key)
    if current is None:
        return Resolution(
            candidate=candidate,
            reason=f"{parameter.key} is not set in this setup",
        )

    if not parameter.is_legal(current):
        # The stored value is outside the range the car declares, so the
        # unit the parameter is stored in is not the one that was declared.
        # Nothing can be written until that is settled.
        return Resolution(
            candidate=candidate,
            reason=(
                f"{parameter.key} holds {current:g}, outside the range "
                f"{spec.car_id} declares ({parameter.minimum:g}..{parameter.maximum:g}); "
                "the unit it is stored in is not settled, so it is not changed"
            ),
        )

    direction = direction_of(candidate.change)
    amount = candidate.amount if candidate.amount is not None else 1.0

    # An adjustment the car declares with no step has no grid, and a change
    # cannot be placed on one. That is a different answer from being out of
    # range, and saying which is which is what lets the driver know whether
    # the car can be adjusted at all.
    if not parameter.stores_click_index and parameter.step <= 0.0:
        return Resolution(
            candidate=candidate,
            reason=(
                f"{parameter.key} declares no step ({parameter.step:g}), so there is no "
                "grid to place a change on"
            ),
        )

    after = _target(parameter, current, direction, amount, candidate.amount_unit)

    # A value a sweep found fastest is a measurement of this car here, and a
    # measurement beats a rule of thumb. Where one exists for this adjustment
    # and it cleared the sweep's own scatter, the change goes to that value
    # rather than one step from where the car is.
    from_sweep = False
    if measured is not None and parameter.key in measured:
        swept = measured[parameter.key]
        if parameter.stores_click_index:
            swept = parameter.minimum + round(
                (swept - parameter.minimum) / parameter.step
            ) * parameter.step
        if parameter.physical_is_legal(swept):
            after = swept
            from_sweep = True

    if after is None:
        return Resolution(
            candidate=candidate,
            reason=(
                f"{parameter.key} is at the end of its range; the change would land "
                f"outside {parameter.minimum:g}..{parameter.maximum:g}"
            ),
        )
    if after == current:
        return Resolution(
            candidate=candidate,
            reason=(
                f"{parameter.key} is already at the value the sweep found fastest"
                if from_sweep
                else f"{parameter.key} is already at the value this rule asks for"
            ),
        )

    floor = _pressure_floor(spec, parameter.key)
    if floor is not None and after < floor:
        return Resolution(
            candidate=candidate,
            reason=(
                f"{parameter.key} would fall to {after:g} psi, below the "
                f"{floor:g} psi the car is set up with when cold"
            ),
        )

    # The other corner of the same axle, when there is one. It is part of
    # the same change: a car with one soft front spring and one stiff is a
    # car that pulls, and what it does in a corner then says more about
    # the asymmetry than about the balance.
    sibling = None
    sibling_key = corner_sibling(parameter.key)
    if sibling_key:
        sibling_parameter = spec.parameters.get(sibling_key)
        sibling_current = setup.get(sibling_key) if sibling_parameter else None
        if sibling_parameter is not None and sibling_current is not None:
            # A sweep drove both corners of the axle at the same value, so a
            # change taken from a sweep goes to that value on both of them.
            # Taking one from the sweep and the other from the rule would
            # leave the car asymmetric, which is what the pair exists to
            # avoid.
            swept_sibling = measured.get(sibling_key) if measured else None
            if (
                from_sweep
                and swept_sibling is not None
                and sibling_parameter.physical_is_legal(swept_sibling)
            ):
                sibling_after = swept_sibling
            else:
                sibling_after = _target(
                    sibling_parameter,
                    sibling_current,
                    direction,
                    amount,
                    candidate.amount_unit,
                )
            if sibling_after is not None and sibling_after != sibling_current:
                sibling = (sibling_key, sibling_current, sibling_after)

    return Resolution(
        candidate=candidate,
        change=Change(
            parameter=parameter.key,
            direction=candidate.change,
            before_stored=current,
            after_stored=after,
            amount=abs(after - current),
            expected=candidate.expected,
            counter_effect=candidate.counter_effect,
            sibling=sibling,
        ),
    )


def resolve_plan(
    spec: CarSpec,
    setup: SetupValues,
    candidates: tuple[Candidate, ...],
) -> tuple[Change | None, tuple[Resolution, ...]]:
    """The first change to make, and what became of every candidate.

    The candidates arrive in the global tuning order, so the first one
    that can be made is the one to make: the discipline in requirement R4
    is a gate and not a preference.
    """
    resolutions: list[Resolution] = []
    for candidate in candidates:
        resolution = resolve(spec, setup, candidate)
        resolutions.append(resolution)
        if resolution.made:
            return resolution.change, tuple(resolutions)
    return None, tuple(resolutions)


def hypotheses(
    parameter: SetupParameter, rules: Iterable[Rule], before: float, after: float
) -> list[tuple[Rule, Candidate]]:
    """Every rule that proposes this change, in the direction it actually went.

    A change on its own does not say what it is supposed to prove. The front
    springs, made softer, is what the understeer rule asks for and what the
    bottoming rule asks for, and the two predict different things: one says
    the understeer falls, the other says the car stops bottoming out. So
    the rule is part of the hypothesis, and a verification that does not say
    which rule it is testing is testing whichever one happens to be first.

    The direction is read in the rule's own words, against the range the car
    declares, so a rule that asks for "more camber" and a rule that asks for
    a "softer spring" are both understood.
    """
    direction = 1 if after > before else -1
    found: list[tuple[Rule, Candidate]] = []
    for rule in rules:
        for candidate in rule.candidates:
            if candidate.parameter != parameter.key:
                continue
            if direction_of(candidate.change) == direction:
                found.append((rule, candidate))
    return found
