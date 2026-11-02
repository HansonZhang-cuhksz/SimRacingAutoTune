"""Let the car's behaviour steer the search.

The optimizer ranks candidates by what they are predicted to be worth in lap
time. That is the scoreboard, and it is not the engineer's reasoning: a car
that pushes on entry is telling you which adjustment to reach for, and a
search that ignores the telling spends its stints on moves the rule book
already orders differently.

This module joins the two. After every stint the session is measured the way
`diagnose` measures it, the rule book is asked what to do, and the answer is
what the next proposal is weighed against — so a search that is told "entry
understeer, the front bar is one step too stiff" tries that before it tries
whatever the prior finds attractive.

What it does not do is decide. The rule book names a parameter and a
direction; the search still drives the laps and still counts them. The
indication changes the order, never the evidence.
"""

from __future__ import annotations

from dataclasses import dataclass

from .optimizer import Prediction
from .search import SetupPoint


@dataclass(frozen=True)
class Indication:
    """What the car's behaviour says to change, and which rule said it."""

    symptom: str
    rule_id: str
    parameter: str
    #: +1 for more of it in the stored representation, -1 for less, 0 for
    #: whichever the rule leaves open.
    direction: int
    mechanism: str
    falsifier: str

    def matches(self, parameter: str, before: float, after: float) -> bool:
        """Whether one change is the one the indication asks for."""
        if parameter.upper() != self.parameter.upper():
            return False
        if self.direction == 0:
            return after != before
        return (after - before) * self.direction > 0


def indication_from_plan(plan, symptom: str) -> Indication | None:
    """The engineer's next change, as something the search can weigh.

    A plan with no change is not an indication: the rule book has nothing to
    say, and the search falls back to what it would have done anyway.
    """
    candidate = getattr(plan, "candidate", None)
    prescription = getattr(plan, "prescription", None)
    change = getattr(plan, "change", None)
    if candidate is None or prescription is None or change is None:
        return None
    before_raw = getattr(change, "before_stored", getattr(change, "before_physical", None))
    after_raw = getattr(change, "after_stored", getattr(change, "after_physical", None))
    try:
        before = float(before_raw)
        after = float(after_raw)
    except (TypeError, ValueError):
        return None
    direction = 0
    if after > before:
        direction = 1
    elif after < before:
        direction = -1
    return Indication(
        symptom=symptom,
        rule_id=getattr(prescription, "rule_id", ""),
        parameter=str(getattr(candidate, "parameter", "")),
        direction=direction,
        mechanism=getattr(prescription, "mechanism", ""),
        falsifier=getattr(prescription, "falsifier", ""),
    )


class DiagnosisGuidedPredictor:
    """A proposal model that puts the indicated change first.

    It wraps another predictor — the physics prior, or the prior with the
    Gaussian process over its residual — and asks it as before. What changes
    is the uncertainty attached to a candidate the rule book asked for: that
    candidate is ranked as the more promising of two otherwise equal moves,
    so it is measured next.

    Only the ordering changes. The predicted mean is untouched, the numbers
    the certificate is built from are untouched, and a stint is still what
    decides whether the indication was right.
    """

    #: How much more optimistic an indicated move is made. Candidates are
    #: ranked by `mean - radius`, so a wider radius is what advances one — the
    #: same optimism the proposal model already uses to explore, spent on the
    #: change the car asked for.
    OPTIMISM_S = 0.5

    def __init__(self, space, inner) -> None:
        self.space = space
        self.inner = inner
        self.indication: Indication | None = None
        self.from_point: SetupPoint | None = None

    def guide(
        self,
        indication: Indication | None,
        from_point: SetupPoint | None = None,
    ) -> None:
        """Take the engineer's current reading of the car."""
        self.indication = indication
        if from_point is not None:
            self.from_point = from_point

    def observe(self, measurement) -> None:
        """Pass a measurement on, so an inner adaptive model still learns.

        The optimizer gives every measurement to its predictor under this
        name, which is why the indication has one of its own.
        """
        inner_observe = getattr(self.inner, "observe", None)
        if inner_observe is not None:
            inner_observe(measurement)

    def __call__(self, point: SetupPoint) -> Prediction:
        prediction = self.inner(point)
        indication = self.indication
        anchor = self.from_point if self.from_point is not None else self.space.baseline
        if indication is None or point == anchor:
            return prediction
        for index, axis in enumerate(self.space.axes):
            names = axis.members or (axis.key,)
            if not any(
                name.upper() == indication.parameter.upper() for name in names
            ):
                continue
            before = anchor.values[index]
            after = point.values[index]
            if indication.matches(axis.key, before, after):
                return Prediction(
                    prediction.mean_lap_s,
                    prediction.radius_s + self.OPTIMISM_S,
                )
        return prediction
