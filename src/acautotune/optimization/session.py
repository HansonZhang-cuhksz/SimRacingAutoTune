from __future__ import annotations

from collections.abc import Callable

from ..telemetry.features import SessionAnalysis

from .search import Measurement, SearchSpace, SearchSpaceError, SetupPoint
from .telemetry import measurement_from_session


ApplySetup = Callable[[SetupPoint], None]
DriveSession = Callable[[SetupPoint], SessionAnalysis]


class SessionEvaluator:
    """Bridge one legal setup change to one measured AI driving stint."""

    def __init__(
        self,
        space: SearchSpace,
        apply_setup: ApplySetup,
        drive_session: DriveSession,
        *,
        confidence: float = 0.95,
    ) -> None:
        self.space = space
        self.apply_setup = apply_setup
        self.drive_session = drive_session
        self.confidence = confidence
        self.physical_point = space.baseline

    def __call__(self, point: SetupPoint) -> Measurement:
        self.space.validate(point)
        if point != self.physical_point:
            change = self.space.single_change(self.physical_point, point)
            if change is None:
                raise SearchSpaceError(
                    "a live evaluator may apply only one setup parameter per stint"
                )
            self.apply_setup(point)
            self.physical_point = point
        session = self.drive_session(point)
        return measurement_from_session(
            point, session, confidence=self.confidence
        )
