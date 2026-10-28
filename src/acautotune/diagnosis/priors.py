"""What one step of a change did on this car, here.

The atlas stores what was tried and what came of it. On its own that is a
record; what a race engineer keeps is the knowledge that comes out of it:
that one click of the front bar on this car moved the understeer ratio by so
much, and cost so much lap time, and that the springs did more for the same
symptom.

The knowledge is per car and per track, because the same click does not do
the same thing on two cars, or on the same car at two tracks. It is
therefore derived from the atlas and not written down twice.

The effect is given per step, because a step is what a change is made in:
one click of a click-index adjustment, one step of a physical one. The
car's own declaration says how big a step is, so nothing here is a number
picked by this project.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Prior:
    """What one step of one adjustment did on this car, here."""

    parameter: str
    measure: str
    steps: float
    before: float
    after: float
    effect: float
    per_step: float
    lap_time_effect_s: float | None
    verdict: str

    def describe(self) -> str:
        """One line saying what one step of this adjustment did."""
        line = (
            f"one step of {self.parameter} moved {self.measure} by "
            f"{self.per_step:+.4f} on this car here"
        )
        if self.lap_time_effect_s is not None:
            line += f", and the best lap by {self.lap_time_effect_s:+.3f} s"
        return line

def _steps_of(spec: object, parameter: str, before: float, after: float) -> float:
    """How many steps the adjustment was moved.

    An adjustment the car stores as a click index stores the index itself,
    so the clicks are the difference between the two values. An adjustment
    the car stores as a physical value is moved in the steps the car
    declares, and the step is the car's own.
    """
    declared = spec.parameters.get(parameter.upper())  # type: ignore[attr-defined]
    if declared is None:
        return abs(after - before)
    if declared.stores_click_index:  # type: ignore[attr-defined]
        return abs(after - before)
    step = float(declared.step)  # type: ignore[attr-defined]
    if step <= 0:
        return abs(after - before)
    return abs(after - before) / step


def priors(
    atlas: object,
    spec: object,
    car_id: str,
    track_id: str,
) -> tuple[Prior, ...]:
    """What each change did on this car, here, per step of the adjustment.

    The measures a change moved are the ones the change was supposed to
    move, and the effect is given per step, so that a change of one click
    and a change of ten can be compared.
    """
    found: list[Prior] = []
    for response in getattr(atlas, "responses", ()):  # type: ignore[attr-defined]
        if response.car_id.casefold() != car_id.casefold():
            continue
        if response.track_id.casefold() != track_id.casefold():
            continue
        steps = _steps_of(spec, response.parameter, response.before, response.after)
        if steps <= 0:
            continue
        lap_effect = None
        if (
            response.lap_time_before_s is not None
            and response.lap_time_after_s is not None
        ):
            lap_effect = (
                float(response.lap_time_after_s) - float(response.lap_time_before_s)
            ) / steps
        for measure in response.measures:
            effect = float(measure.after) - float(measure.before)
            found.append(
                Prior(
                    parameter=response.parameter,
                    measure=measure.name,
                    steps=steps,
                    before=float(measure.before),
                    after=float(measure.after),
                    effect=effect,
                    per_step=effect / steps,
                    lap_time_effect_s=lap_effect,
                    verdict=response.verdict,
                )
            )
    return tuple(found)


def for_parameter(
    atlas: object,
    spec: object,
    car_id: str,
    track_id: str,
    parameter: str,
) -> tuple[Prior, ...]:
    """What the changes to one adjustment did on this car, here."""
    return tuple(
        prior
        for prior in priors(atlas, spec, car_id, track_id)
        if prior.parameter.casefold() == parameter.casefold()
    )
