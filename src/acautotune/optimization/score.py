from __future__ import annotations

from dataclasses import dataclass

# Checking the time layer against the car.
#
# The time layer says what a change is worth in lap time before the car is
# driven. That is a prediction, and a prediction that is never checked is
# advice that cannot be wrong. This module scores it.
#
# The comparison is between the lap time the model predicted for the change
# and the lap time the car actually gained or lost, both measured against the
# same session. The pace of a driven lap moves on its own, and the yardstick
# for that is the scatter of the car's own best laps at this track, so a
# difference inside that scatter is not called a result in either direction.

HELD = "held"
FAILED = "failed"
UNSCORED = "unscored"


@dataclass(frozen=True)
class Score:
    """What became of the time layer's prediction."""

    verdict: str
    predicted_s: float
    measured_s: float
    reason: str

    @property
    def held(self) -> bool:
        return self.verdict == HELD

    @property
    def failed(self) -> bool:
        return self.verdict == FAILED

    @property
    def error_s(self) -> float:
        """How far the prediction was from what happened, in seconds."""
        return self.predicted_s - self.measured_s


def score(
    predicted_s: float | None,
    measured_s: float | None,
    yardstick_s: float | None,
) -> Score:
    """Score one prediction against what the car did.

    `predicted_s` is what the model said the change was worth, and
    `measured_s` is what the car gained or lost, both negative for a gain.

    The prediction holds when the two agree to within the scatter the car's
    own lap time has here. It fails when they disagree by more than that,
    which is the case that matters: a model that is wrong by more than the
    driving is wrong about the car.

    With no yardstick there is nothing to judge against, and with no
    measurement or no prediction there is nothing to judge. Both are
    reported as unscored rather than as a pass, because a prediction nobody
    could check has not been checked.
    """
    if predicted_s is None:
        return Score(
            verdict=UNSCORED,
            predicted_s=0.0,
            measured_s=measured_s if measured_s is not None else 0.0,
            reason="the time layer made no prediction about this change",
        )
    if measured_s is None:
        return Score(
            verdict=UNSCORED,
            predicted_s=predicted_s,
            measured_s=0.0,
            reason="the session that followed was not timed, so there is nothing to score",
        )
    if yardstick_s is None or yardstick_s <= 0.0:
        return Score(
            verdict=UNSCORED,
            predicted_s=predicted_s,
            measured_s=measured_s,
            reason=(
                "there are too few rounds on this car here to say how much its lap "
                "time moves on its own, so the prediction cannot be judged"
            ),
        )

    difference = abs(predicted_s - measured_s)
    if difference <= yardstick_s:
        return Score(
            verdict=HELD,
            predicted_s=predicted_s,
            measured_s=measured_s,
            reason=(
                f"the model said {predicted_s:+.3f} s and the car did "
                f"{measured_s:+.3f} s, which is inside the {yardstick_s:.3f} s the "
                "lap time moves here on its own"
            ),
        )
    return Score(
        verdict=FAILED,
        predicted_s=predicted_s,
        measured_s=measured_s,
        reason=(
            f"the model said {predicted_s:+.3f} s and the car did "
            f"{measured_s:+.3f} s, which is further apart than the "
            f"{yardstick_s:.3f} s the lap time moves here on its own"
        ),
    )
