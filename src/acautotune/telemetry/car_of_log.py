"""Whether the log is the car it is being read against.

A telemetry log says nothing about whose car it was, so a log of one car can
be read against another car's own files -- its mass, its tyres, its setup, its
damper bands -- and every number taken from it is then wrong without anything
saying so. It happened on this machine: the sessions of 28 October were a
different car at a different track from the session of 27 October, and the grip
command would have reported a figure for one car measured on the other.

The bridge now writes the car's name and the track's name into the log's own
sidecar, and this checks them.
"""

from __future__ import annotations

from ..ac.cars import CarSpec


#: The car's name as the game writes it, compared without the parts that only
#: differ in how they are spaced or punctuated.
def _same_name(one: str, other: str) -> bool:
    """Whether two names the game wrote are the same name."""
    def plain(text: str) -> str:
        return "".join(
            character for character in text.lower() if character.isalnum()
        )

    return plain(one) == plain(other)


def the_names_the_car_answers_to(spec: CarSpec | None) -> tuple[str, ...]:
    """Every name this car is called by.

    The game may report a car by the name it shows -- "BMW Z4 GT3" -- or by the
    folder it lives in -- "bmw_z4_gt3". Both are this car, so both are accepted,
    and a name that is neither is another car.
    """
    if spec is None:
        return ()
    names = [spec.car_id]
    if spec.screen_name:
        names.append(spec.screen_name)
    return tuple(names)


def _a_name(value: object) -> str | None:
    """A name written in the log's sidecar, or None when it is not a name.

    A bridge older than 0.7.0 wrote whatever the game answered. Measured on
    this machine: the car answered with its own name and the track answered
    with the number -1, so the sidecar said the session was driven on a track
    called -1. A number is not a name, and reading one as a track says the
    session was somewhere it was not.
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        float(text)
    except ValueError:
        return text
    return None


def whose_car(log, spec: CarSpec | None) -> str | None:
    """The name of the car a log was written in, when the log says."""
    return _a_name(log.meta.get("car_name"))


def which_track(log) -> str | None:
    """The track a log was written on, when the log says."""
    return _a_name(log.meta.get("track_name"))


def the_car_is_wrong(log, spec: CarSpec | None) -> str | None:
    """Why the log is not the car it is being read against, or None.

    A log that does not say whose car it was is not wrong: it is silent, and
    the tool says so rather than refusing a session it cannot check.
    """
    if spec is None:
        return None
    recorded = whose_car(log, spec)
    if recorded is None:
        return None
    if any(_same_name(recorded, name) for name in the_names_the_car_answers_to(spec)):
        return None
    return (
        f"the log was written in a {recorded}, and it is being read against "
        f"{spec.car_id}, which the game calls {spec.screen_name}. The numbers "
        f"taken from it would be this car's and that car's at once."
    )


def the_car_is_not_sayable(log) -> str | None:
    """The log does not say whose car it was, which is worth saying once."""
    if whose_car(log, None) is not None:
        return None
    return (
        "the log does not say whose car it was, so it cannot be checked against "
        "the car it is read against"
    )


def may_be_recorded(log) -> str | None:
    """Why a measurement of this log must not be written to the car's atlas.

    The atlas is the record of one car at one track, and everything the tool
    says afterwards is read out of it: the scatter the refusals use, the fastest
    run, the priors a prescription quotes. A record whose car could not be
    established is a guess at the bottom of all of that, and three of them got
    in on this machine -- a Z4's change "measured" against a Cadillac's session,
    with the distance between two tracks recorded as a change of 56 seconds.

    So a measurement of a log that does not say whose car it was is reported to
    the person who asked and not written down. A log that names this car is
    written down as before.
    """
    if whose_car(log, None) is not None:
        return None
    return (
        "the log does not say whose car it was, so this measurement is not written "
        "into the car's atlas: a record whose car cannot be established is a guess "
        "underneath every number the tool reads out of it"
    )
