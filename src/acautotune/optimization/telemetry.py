from __future__ import annotations

import math

from ..diagnosis.pace import standard_error, steady_laps
from ..telemetry.features import SessionAnalysis
from .search import Measurement, SearchSpaceError, SetupPoint

MIN_STEADY_LAPS = 3
SIGNIFICANCE_RADIUS = 2.0


class UnmeasurableSession(SearchSpaceError):
    """A stint the car ran without producing enough laps to be evidence.

    This is not a fault in the program: a lap the game declines to count, or
    a session the car crawled through, leaves fewer steady laps than the gate
    requires. It is the measurement that is missing, not the run — measured on
    this machine, one such stint aborted a run that had already measured five
    and threw all of them away.
    """


def measurement_from_session(
    point: SetupPoint,
    session: SessionAnalysis,
    *,
    confidence: float = 0.95,
) -> Measurement:
    """Turn a recorded session into optimizer evidence.

    Only steady racing laps are evidence for setup quality. The minimum is
    deliberate: fewer laps cannot support the project's car-versus-driver
    statistical gate. The radius is a two-standard-error noise estimate, so
    the optimizer cannot treat a small, noisy difference as a real gain.
    """
    laps = steady_laps(session)
    if len(laps) < MIN_STEADY_LAPS:
        raise UnmeasurableSession(
            f"a setup needs at least {MIN_STEADY_LAPS} steady laps; "
            f"the session provided {len(laps)}"
        )
    mean = sum(laps) / len(laps)
    radius = SIGNIFICANCE_RADIUS * standard_error(laps)
    if not math.isfinite(mean) or not math.isfinite(radius):
        raise SearchSpaceError("session lap evidence is not finite")
    return Measurement(
        point=point,
        mean_lap_s=mean,
        radius_s=radius,
        laps=len(laps),
        confidence=confidence,
    )
