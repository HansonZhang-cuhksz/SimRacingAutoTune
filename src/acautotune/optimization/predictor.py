from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol

from .optimizer import Prediction
from .search import SearchSpace, SetupPoint


class SetupPricer(Protocol):
    """The part of the vehicle model that prices one legal setup move."""

    def worth(self, parameter: str, before_stored: float, after_stored: float) -> float | None:
        """Return a modelled lap-time delta, or None when the model is silent."""


@dataclass
class PhysicsPrior:
    """Rank proposals with the car model while keeping unknown effects uncertain.

    The existing time layer prices the aero and ride-height effects it can
    derive from the car's own files. Other adjustments remain exploratory:
    they receive a wider proposal radius and are never treated as measured
    evidence or as a certificate bound.
    """

    space: SearchSpace
    pricer: SetupPricer | None = None
    unknown_radius_s: float = 1.0
    known_radius_s: float = 0.25

    def __post_init__(self) -> None:
        if not math.isfinite(self.unknown_radius_s) or self.unknown_radius_s <= 0.0:
            raise ValueError("the unknown physics radius must be finite and positive")
        if not math.isfinite(self.known_radius_s) or self.known_radius_s < 0.0:
            raise ValueError("the known physics radius must be finite and non-negative")
        if self.unknown_radius_s < self.known_radius_s:
            raise ValueError("the unknown physics radius must cover the known radius")

    def __call__(self, point: SetupPoint) -> Prediction:
        """Return an optimistic proposal score for one legal setup point."""
        self.space.validate(point)
        if self.pricer is None:
            return Prediction(0.0, self.unknown_radius_s)

        delta = 0.0
        unknown = False
        for axis, before, after in zip(
            self.space.axes, self.space.baseline.values, point.values, strict=True
        ):
            if before == after:
                continue
            worth = self.pricer.worth(axis.key, before, after)
            if worth is None:
                unknown = True
                continue
            if not math.isfinite(worth):
                raise ValueError(f"the physics model returned a non-finite value for {axis.key}")
            delta += worth

        return Prediction(delta, self.unknown_radius_s if unknown else self.known_radius_s)
