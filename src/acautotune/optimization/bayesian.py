from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import Matern, WhiteKernel

from .optimizer import Prediction
from .search import Measurement, SearchSpace, SetupPoint

Prior = Callable[[SetupPoint], Prediction]


@dataclass
class GaussianResidualPredictor:
    """Learn the car/track residual around a physics proposal prior.

    The prior supplies the modelled setup effect. Measured stints train a
    Gaussian process on the difference between that prior and the observed lap
    time. The posterior is used only to rank the next experiment; the global
    certificate still requires an independently validated lower bound.
    """

    space: SearchSpace
    prior: Prior
    exploration_z: float = 2.0
    _measurements: dict[SetupPoint, Measurement] = field(default_factory=dict, init=False)
    _baseline_offset_s: float = field(default=0.0, init=False)
    _has_baseline: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        if not math.isfinite(self.exploration_z) or self.exploration_z <= 0.0:
            raise ValueError("the Bayesian exploration factor must be finite and positive")

    def _features(self, point: SetupPoint) -> tuple[float, ...]:
        self.space.validate(point)
        values = []
        for axis, stored in zip(self.space.axes, point.values, strict=True):
            physical = axis.parameter.to_physical(stored)
            endpoints = axis.physical_values
            span = endpoints[-1] - endpoints[0]
            values.append(0.0 if span == 0.0 else (physical - endpoints[0]) / span)
        return tuple(values)

    def observe(self, measurement: Measurement) -> None:
        """Add one measured stint to the residual model."""
        self.space.validate(measurement.point)
        if measurement.point in self._measurements:
            self._measurements[measurement.point] = measurement
            return
        self._measurements[measurement.point] = measurement
        if measurement.point == self.space.baseline and not self._has_baseline:
            self._baseline_offset_s = (
                measurement.mean_lap_s - self.prior(measurement.point).mean_lap_s
            )
            self._has_baseline = True

    def _posterior(self) -> GaussianProcessRegressor | None:
        if len(self._measurements) < 2 or not self.space.axes:
            return None
        rows = tuple(self._measurements.values())
        features = np.asarray([self._features(row.point) for row in rows], dtype=float)
        targets = np.asarray(
            [
                row.mean_lap_s
                - self._baseline_offset_s
                - self.prior(row.point).mean_lap_s
                for row in rows
            ],
            dtype=float,
        )
        noise = np.asarray([max(row.radius_s, 1e-3) ** 2 for row in rows], dtype=float)
        model = GaussianProcessRegressor(
            kernel=Matern(length_scale=1.0, nu=2.5)
            + WhiteKernel(noise_level=1e-3, noise_level_bounds="fixed"),
            alpha=noise,
            normalize_y=True,
            optimizer=None,
            random_state=0,
        )
        model.fit(features, targets)
        return model

    def __call__(self, point: SetupPoint) -> Prediction:
        """Return a posterior mean and optimistic uncertainty radius."""
        base = self.prior(point)
        model = self._posterior()
        if model is None:
            return base
        mean, standard_deviation = model.predict(
            np.asarray([self._features(point)], dtype=float), return_std=True
        )
        posterior_mean = self._baseline_offset_s + base.mean_lap_s + float(mean[0])
        posterior_radius = max(base.radius_s, self.exploration_z * float(standard_deviation[0]))
        return Prediction(posterior_mean, posterior_radius)
