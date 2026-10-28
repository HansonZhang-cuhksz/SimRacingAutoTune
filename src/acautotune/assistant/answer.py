from __future__ import annotations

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


@dataclass(frozen=True)
class Facts:
    """What the tool worked out, as the model is given it."""

    lines: tuple[str, ...] = ()
    numbers: dict[str, float] = field(default_factory=dict)

    def text(self) -> str:
        """The facts as one block of text."""
        return "\n".join(self.lines)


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
