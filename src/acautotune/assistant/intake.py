from __future__ import annotations

import json
from dataclasses import dataclass

from ..diagnosis.playbook import Complaint
from ..diagnosis.rules import PHASES, SPEED_REGIMES, SYMPTOM_CLASSES
from .client import LlmSettings, ask_any

# Reading what the driver said.
#
# This is one of the two things only a model does: it turns "the car is
# nervous on turn-in but the back feels planted" into the fields the rule
# book is keyed on. It is not allowed to decide anything the tool decides:
# the symptom vocabulary is the rule book's own, so a symptom no rule
# covers cannot be answered at all, and the one thing the driver still has
# to say is asked for once, not for everything.

INTAKE_SYSTEM = (
    "You are a race engineer listening to a driver describe his car. "
    "Answer with one JSON object and nothing else. "
    "The object has the keys symptom_class, phase, speed_regime, context and question. "
    "symptom_class is one of: {classes}. "
    "phase is one of: {phases}. "
    "speed_regime is one of: {speeds}. "
    "context is a list of the words the driver used. "
    "question is the one thing that would change the answer and that the driver "
    "has not said, and an empty string when nothing is missing. "
    "Use \"any\" when the driver did not say. "
    "Never name a symptom the driver did not describe."
)


class IntakeError(RuntimeError):
    """Raised when the model's answer is not a complaint the rule book can use."""


@dataclass(frozen=True)
class Intake:
    """What the driver said, as the rule book reads it."""

    complaint: Complaint
    question: str = ""

    @property
    def complete(self) -> bool:
        """Whether the complaint has everything the rules need."""
        return not self.question


def _parse(text: str) -> dict:
    """The model's answer as an object."""
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise IntakeError(f"the model did not answer with a complaint: {text[:200]!r}")
    try:
        document = json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise IntakeError(f"the model's complaint was not readable: {error}") from error
    if not isinstance(document, dict):
        raise IntakeError("the model's complaint was not an object")
    return document


def intake(candidates: list[LlmSettings], message: str) -> Intake:
    """The driver's words, turned into a complaint the rule book can answer.

    Each model on the machine is asked in turn, and the first answer is the
    one read.
    """
    system = INTAKE_SYSTEM.format(
        classes=", ".join(SYMPTOM_CLASSES),
        phases=", ".join(PHASES),
        speeds=", ".join(SPEED_REGIMES),
    )
    text, _settings = ask_any(candidates, system, message)
    return read_complaint(text)


def read_complaint(text: str) -> Intake:
    """The model's answer, read as a complaint the rule book can answer.

    The answer is checked against the rule book's own vocabulary, because a
    symptom no rule covers cannot be answered at all, and the driver is
    better served by being told that than by an answer about something
    else.
    """
    document = _parse(text)

    symptom_class = str(document.get("symptom_class", "")).strip().lower()
    if symptom_class not in SYMPTOM_CLASSES:
        raise IntakeError(
            f"the model named the symptom {symptom_class!r}, which no rule covers"
        )
    phase = str(document.get("phase", "any")).strip().lower()
    if phase not in PHASES:
        raise IntakeError(f"the model named the phase {phase!r}, which no rule covers")
    speed_regime = str(document.get("speed_regime", "any")).strip().lower()
    if speed_regime not in SPEED_REGIMES:
        raise IntakeError(
            f"the model named the speed regime {speed_regime!r}, which no rule covers"
        )
    raw_context = document.get("context")
    context = tuple(str(item) for item in raw_context) if isinstance(raw_context, list) else ()

    return Intake(
        complaint=Complaint(
            symptom_class=symptom_class,
            phase=phase,
            speed_regime=speed_regime,
            context=context,
        ),
        question=str(document.get("question", "")).strip(),
    )
