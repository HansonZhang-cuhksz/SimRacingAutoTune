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


def whose_car(log, spec: CarSpec | None) -> str | None:
    """The name of the car a log was written in, when the log says."""
    name = log.meta.get("car_name")
    if name is None:
        return None
    name = name.strip()
    return name or None


def which_track(log) -> str | None:
    """The track a log was written on, when the log says."""
    name = log.meta.get("track_name")
    if name is None:
        return None
    name = name.strip()
    return name or None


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
    if not spec.screen_name:
        return None
    if _same_name(recorded, spec.screen_name):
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
