from __future__ import annotations

import re
from dataclasses import dataclass, field

from .client import LlmSettings, ask_any

# Saying it back.
#
# This is the other thing only a model does: it takes the facts the tool
# worked out and says them in the driver's language. It is given the facts
# and nothing else, and it is told that a number which is not in the facts
# is a number it made up.

ANSWER_SYSTEM = (
    "You are a race engineer talking to the driver who is in the car. "
    "Answer only from the facts you are given. "
    "Never state a number that is not in the facts, and never name a setting "
    "that is not in the facts. "
    "Say what the car is doing, what to change, what the change will cost, and "
    "what to watch for on the next run. "
    "Plain words, no jargon, no headings, no lists of numbers without saying what "
    "they mean. Four sentences at most."
)

#: How far a number in the answer may sit from a number in the facts and
#: still be the same number, as a fraction.
#:
#: The facts carry four decimals, and an answer that quotes them rounded is
#: quoting the same number.
TOLERANCE = 0.01

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


@dataclass(frozen=True)
class Facts:
    """What the tool worked out, as the model is given it."""

    lines: tuple[str, ...] = ()
    numbers: dict[str, float] = field(default_factory=dict)

    def text(self) -> str:
        """The facts as one block of text."""
        return "\n".join(self.lines)


def numbers_in(text: str) -> tuple[float, ...]:
    """The numbers a piece of text carries."""
    return tuple(float(match.group()) for match in _NUMBER.finditer(text))


def _same(one: float, other: float) -> bool:
    """Whether two numbers are the same number, allowing for the rounding."""
    scale = max(abs(one), abs(other), 1.0)
    return abs(one - other) <= TOLERANCE * scale


def invented_numbers(answer: str, facts: Facts) -> tuple[float, ...]:
    """The numbers in the answer that are not among the facts.

    The model is told that a number which is not among the facts is one it
    made up. This is the check that the telling is worth something: every
    number the answer carries is compared with the numbers the facts carry,
    and the ones that match nothing are given back.

    The facts' own text counts, because it holds the values of the
    adjustments and the lap times, and the driver is entitled to hear them
    again. A number that matches nothing is reported, not refused: the
    answer is the model's to say, and the tool's numbers are the ones
    printed beside it.
    """
    allowed = numbers_in(facts.text()) + tuple(facts.numbers.values())
    if not allowed:
        return ()
    missing: list[float] = []
    for number in numbers_in(answer):
        if not any(_same(number, candidate) for candidate in allowed):
            missing.append(number)
    return tuple(missing)


def answer(
    candidates: list[LlmSettings], question: str, facts: Facts
) -> tuple[str, LlmSettings]:
    """The facts, said back in the driver's language.

    Each model on the machine is asked in turn, and the first answer is the
    one used. The model that answered is given back with it, so that the
    driver can be told which one it was.
    """
    prompt = (
        f"The facts the tool measured:\n{facts.text()}\n\n"
        f"The driver says: {question}\n\n"
        "Answer the driver."
    )
    text, settings = ask_any(candidates, ANSWER_SYSTEM, prompt)
    return text.strip(), settings
