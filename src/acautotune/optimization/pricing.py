from __future__ import annotations

from dataclasses import dataclass, field

from ..ac.cars import CarSpec
from ..ac.setups import SetupValues, diff
from .evaluate import Prediction, predict
from .reference import Reference
from .vehicle import (
    Vehicle,
    axle_of_ride_height,
    rod_scale_m,
    wing_angles,
    wing_heights,
)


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
    base_heights: dict[str, float]
    measured_ride_height: dict[str, float]
    yardstick_s: float | None = None
    scale_m: float | None = None
    base: Prediction = field(default=None)  # type: ignore[assignment]

    @property
    def rod_scale_m(self) -> float | None:
        """How much one unit of the ride height adjustment moves the car.

        The stored values are converted to the units the car declares first,
        because a comparison against the car's own rod length is only a
        ratio of units when both are in the same kind of number.
        """
        physical: dict[str, float] = {}
        for key, stored in self.setup.values.items():
            if axle_of_ride_height(key) is None:
                continue
            parameter = self.spec.parameters.get(key)
            if parameter is None:
                continue
            physical[key] = parameter.to_physical(stored)
        return rod_scale_m(self.vehicle.rod_length_m, physical)

    def worth(self, parameter: str, before_stored: float, after_stored: float) -> float | None:
        """What moving one adjustment to a value is worth, in seconds a lap.

        A negative number is a gain. None when the model has nothing to say
        about that adjustment.
        """
        key = parameter.upper()
        axle = axle_of_ride_height(key)
        if axle is not None:
            # A ride height change is priced when a wing of that axle has an
            # aero table written against the height, because that is what the
            # height moves. On a car whose aero does not read the height, the
            # height moves nothing in this model. And the setup's own unit has
            # to be known, or the height cannot be worked out at all.
            scale = self.rod_scale_m
            if not self._height_table_on(axle) or scale is None:
                return None
            if not self.spec.parameter(key).is_legal(after_stored):
                return None
            changed = self.setup.with_value(key, after_stored)
            heights = self._heights_for(changed, scale)
            after = predict(
                self.reference,
                self.vehicle,
                self.base_angles,
                self.base_angles,
                self.base_heights,
                heights,
            )
            return after.lap_time_s - self.base.lap_time_s
        if key not in self.base_angles:
            return None
        if self.spec.has(key) and not self.spec.parameter(key).is_legal(after_stored):
            return None
        changed = self.setup.with_value(key, after_stored)
        angles = wing_angles(self.spec, changed)
        heights = self._heights_for(changed, self.rod_scale_m)
        after = predict(
            self.reference, self.vehicle, self.base_angles, angles, self.base_heights, heights
        )
        return after.lap_time_s - self.base.lap_time_s

    def _height_table_on(self, axle: str) -> bool:
        """Whether an axle carries a wing whose aero reads the ride height."""
        for wing in self.spec.aero.wings:
            if not wing.height_lift.points:
                continue
            if axle == "front" and wing.position_m[2] > 0.0:
                return True
            if axle == "rear" and wing.position_m[2] < 0.0:
                return True
        return False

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

    def _heights_for(
        self, changed: SetupValues, scale_m: float | None = None
    ) -> dict[str, float]:
        """The wing heights a setup leaves the car running at.

        A change of the ride height moves the wing that hangs off that axle
        by the same amount the rod moves, because the rod is a direct
        pushrod: one millimetre of rod is one millimetre of height. The other
        axle keeps the height the measured lap carried.
        """
        heights = dict(self.base_heights)
        moved = diff(self.spec, self.setup, changed)
        for key, delta in moved.items():
            axle = axle_of_ride_height(key)
            if axle is None or scale_m is None:
                continue
            metres = delta * scale_m
            for wing in self.spec.aero.wings:
                if wing.section not in heights:
                    continue
                over_front = axle == "front" and wing.position_m[2] > 0.0
                over_rear = axle == "rear" and wing.position_m[2] < 0.0
                if over_front or over_rear:
                    heights[wing.section] = self.base_heights[wing.section] + metres
        return heights


def make_pricer(
    reference: Reference,
    vehicle: Vehicle,
    spec: CarSpec,
    setup: SetupValues,
    measured_ride_height: dict[str, float] | None = None,
    yardstick_s: float | None = None,
) -> Pricer:
    """The pricer for one car, one track and one setup.

    The measured ride height is what the reference lap ran at, per axle,
    when the log carries it. Without it, the ride height is not priced,
    because a height that is invented is worse than none.
    """
    base_angles = wing_angles(spec, setup)
    base_heights = wing_heights(spec, setup, measured_ride_height)
    pricer = Pricer(
        reference=reference,
        vehicle=vehicle,
        spec=spec,
        setup=setup,
        base_angles=base_angles,
        base_heights=base_heights,
        measured_ride_height=measured_ride_height or {},
        yardstick_s=yardstick_s,
    )
    pricer.base = predict(reference, vehicle, base_angles, base_angles, base_heights, base_heights)
    return pricer
