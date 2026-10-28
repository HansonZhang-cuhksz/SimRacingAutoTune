from __future__ import annotations

from dataclasses import dataclass, field

from ..ac.cars import CarSpec
from ..ac.setups import SetupValues
from .evaluate import Prediction, predict
from .reference import Reference
from .vehicle import Vehicle, wing_angles


@dataclass
class Pricer:
    """What a change of setup is worth in lap time, according to the time layer.

    The model prices the aerodynamics, because that is what the car's tables
    carry. A spring rate, a damper or a pressure is not in it, and a change
    the model has nothing to say about is neither priced nor refused: it is
    left to the rule book.

    A change the model says costs time is refused only when the cost is
    larger than the yardstick: how much the lap time of this car moves on its
    own at this track. Below that, the difference is inside the driving's
    own noise, and the model does not get to overrule the rule book about
    something it cannot measure.
    """

    reference: Reference
    vehicle: Vehicle
    spec: CarSpec
    setup: SetupValues
    base_angles: dict[str, float]
    yardstick_s: float | None = None
    base: Prediction = field(default=None)  # type: ignore[assignment]

    def worth(self, parameter: str, before_stored: float, after_stored: float) -> float | None:
        """What moving one adjustment to a value is worth, in seconds a lap.

        A negative number is a gain. None when the model has nothing to say
        about that adjustment.
        """
        key = parameter.upper()
        if key not in self.base_angles:
            return None
        if self.spec.has(key) and not self.spec.parameter(key).is_legal(after_stored):
            return None
        changed = self.setup.with_value(key, after_stored)
        angles = wing_angles(self.spec, changed)
        after = predict(self.reference, self.vehicle, self.base_angles, angles)
        return after.lap_time_s - self.base.lap_time_s

    def refusal(
        self, parameter: str, before_stored: float, after_stored: float
    ) -> str | None:
        """Why the change should not be made, or None when it should."""
        worth = self.worth(parameter, before_stored, after_stored)
        if worth is None:
            return None
        if self.yardstick_s is None or worth <= self.yardstick_s:
            return None
        return (
            f"the time layer says this change costs {worth:.3f} s a lap on this "
            f"car at this track, and the lap time moves {self.yardstick_s:.3f} s on "
            "its own here, so the cost is not the driving"
        )


def make_pricer(
    reference: Reference,
    vehicle: Vehicle,
    spec: CarSpec,
    setup: SetupValues,
    yardstick_s: float | None = None,
) -> Pricer:
    """The pricer for one car, one track and one setup."""
    base_angles = wing_angles(spec, setup)
    pricer = Pricer(
        reference=reference,
        vehicle=vehicle,
        spec=spec,
        setup=setup,
        base_angles=base_angles,
        yardstick_s=yardstick_s,
    )
    pricer.base = predict(reference, vehicle, base_angles, base_angles)
    return pricer
