from __future__ import annotations

from dataclasses import dataclass

from .answer import Facts

# What the model is told.
#
# The conversation is given the measurements and nothing else, and every number
# in its answer is checked against that set. So the set is built here, once, and
# both the conversation and the check that runs the conversation over a set of
# complaints use it: two places building it would drift, and the drift would be
# invisible until a model was scolded for a number the tool itself had put in
# front of it.
#
# What is deliberately not in it: a number the tool did not take. A grip that
# could not be measured is left out rather than set to zero, and a change the
# time layer has nothing to say about is left out rather than priced at nothing.
# Both are absences, and an absence is not a measurement.


@dataclass(frozen=True)
class Material:
    """Everything the fact sheet is built from, gathered by the caller."""

    car_id: str
    measurements: tuple[tuple[str, float], ...] = ()
    evidence: tuple[str, ...] = ()
    laps: int = 0
    change: str = ""
    rule_id: str = ""
    worth_s: float | None = None
    grip: float | None = None
    sweeps: tuple[tuple[str, str, int, float, float], ...] = ()
    history: tuple[str, ...] = ()
    #: What came of the change that was prescribed, when the conversation is
    #: given a session that followed it.
    check: tuple[str, ...] = ()
    check_numbers: tuple[tuple[str, float], ...] = ()


def for_the_driver(material: Material) -> Facts:
    """The facts the model is given, and the numbers it is held to."""
    lines = [f"The car is a {material.car_id}."]
    lines.extend(f"{name} = {value:.4f}" for name, value in material.measurements)
    lines.extend(f"the driver says: {line}" for line in material.evidence)
    lines.append(f"the session held {material.laps} laps the game counted.")

    if material.check:
        lines.append("what came of the change that was prescribed:")
        lines.extend(material.check)
    if material.change:
        lines.append(f"the change the tool would make: {material.change}")
    if material.worth_s is not None:
        sign = "faster" if material.worth_s < 0 else "slower"
        lines.append(
            f"the time layer says that change is {abs(material.worth_s):.3f} "
            f"seconds a lap {sign} on this track."
        )
    if material.grip is not None:
        lines.append(
            f"the grip the tyres made in this session, sideways force over the load "
            f"with the temperature divided out, was {material.grip:.3f}."
        )
    for parameter, measured_at, values, fastest, lap_s in material.sweeps:
        lines.append(
            f"a sweep of {parameter} on {measured_at} drove {values} values and "
            f"{fastest:g} was fastest at {lap_s:.3f} seconds."
        )
    if material.history:
        lines.append("what this car has already been told here:")
        lines.extend(material.history)

    numbers = dict(material.measurements)
    if material.worth_s is not None:
        numbers["lap_time_worth_of_the_change"] = abs(material.worth_s)
    if material.grip is not None:
        numbers["grip"] = material.grip
    for parameter, _measured_at, _values, fastest, _lap_s in material.sweeps:
        numbers[f"the_fastest_{parameter.lower()}"] = float(fastest)
    for name, value in material.check_numbers:
        numbers[name] = value

    return Facts(lines=tuple(lines), numbers=numbers)
