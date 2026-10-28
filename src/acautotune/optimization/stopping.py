from __future__ import annotations

from dataclasses import dataclass

# When the search has gone as far as this tool can see.
#
# A round of the loop is a stint of the car. A change worth less than the lap
# time moves on its own at this car and track cannot be told from the driving
# by any number of stints, so a round spent on it measures the driving and not
# the car. Stopping there is a better answer than a number nobody can trust.
#
# Two things are deliberately not reasons to stop. A change the model has
# nothing to say about is not a small change: nothing is known about it, and
# a search that stopped because its model was silent would stop at the second
# round. And with no yardstick there is no way to know how much the lap time
# moves, so nothing can be called too small.


@dataclass(frozen=True)
class Whether:
    """Whether there is anything left worth a stint, and why not."""

    stop: bool
    reason: str = ""


def nothing_left_to_learn(worth_s: float | None, yardstick_s: float | None) -> Whether:
    """Whether the best change left is too small to be worth a stint.

    `worth_s` is what the time layer says the best available change is worth,
    negative for a gain. `yardstick_s` is how much the best lap of a round
    moves on its own at this car and track, which is what the atlas measures
    from the rounds already driven.

    A change the model cannot price, and a yardstick that does not exist, both
    mean the question cannot be answered, and the answer is to carry on.
    """
    if worth_s is None:
        return Whether(stop=False)
    if yardstick_s is None or yardstick_s <= 0.0:
        return Whether(stop=False)
    if abs(worth_s) >= yardstick_s:
        return Whether(stop=False)
    return Whether(
        stop=True,
        reason=(
            f"the best change left is worth {abs(worth_s):.3f} s a lap, and the lap "
            f"time moves {yardstick_s:.3f} s on its own here, so a stint would "
            "measure the driving rather than the car"
        ),
    )
