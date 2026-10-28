from __future__ import annotations

from dataclasses import dataclass

from .profile import solve
from .reference import Reference
from .vehicle import Vehicle


@dataclass(frozen=True)
class Prediction:
    """What the model says about one setup on this track."""

    lap_time_s: float
    measured_lap_time_s: float
    speeds_ms: tuple[float, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def error_s(self) -> float:
        """How far the model is from the lap the car actually drove."""
        return self.lap_time_s - self.measured_lap_time_s


@dataclass(frozen=True)
class Comparison:
    """Two setups, and what the model says the difference between them is."""

    before: Prediction
    after: Prediction

    @property
    def delta_s(self) -> float:
        """How much the change is worth, in seconds a lap.

        A negative number is a gain: the car is quicker.
        """
        return self.after.lap_time_s - self.before.lap_time_s


def predict(
    reference: Reference,
    vehicle: Vehicle,
    base_angles: dict[str, float],
    angles: dict[str, float],
    base_heights: dict[str, float] | None = None,
    heights: dict[str, float] | None = None,
) -> Prediction:
    """What the car would do with a setup, on this track, in this model.

    The base angles are the setup the reference lap was driven with, and the
    angles are the setup being asked about. They are both given, because the
    model measures a change against what the car was already doing: the same
    change on a different car, or on a different track, is a different change.
    """
    profile = solve(reference, vehicle, base_angles, angles, base_heights, heights)
    return Prediction(
        lap_time_s=profile.lap_time_s,
        measured_lap_time_s=reference.lap_time_s,
        speeds_ms=profile.speeds_ms,
        notes=profile.notes,
    )


def compare(
    reference: Reference,
    vehicle: Vehicle,
    base_angles: dict[str, float],
    angles: dict[str, float],
) -> Comparison:
    """The same setup before a change and after it."""
    return Comparison(
        before=predict(reference, vehicle, base_angles, base_angles),
        after=predict(reference, vehicle, base_angles, angles),
    )
