"""Tests for the rule book's signatures.

A signature says what to measure to check that a change did what it claimed.
If the measure is not one the lap carries, the check finds nothing and
reports it as unclear, which is how a signature can quietly stop working.
"""

from __future__ import annotations

from acautotune.diagnosis.rules import DIRECTIONS, default_rules
from acautotune.telemetry.balance import LapBalance

#: The measures a signature may name.
MEASURES = set(LapBalance.__dataclass_fields__)


def test_every_candidate_carries_a_signature() -> None:
    """A change that cannot be checked is a change that is only a claim."""
    unsigned = [
        (rule.id, candidate.parameter)
        for rule in default_rules()
        for candidate in rule.candidates
        if not candidate.signature
    ]

    assert unsigned == []


def test_every_signature_names_a_measure_the_lap_carries() -> None:
    unknown = [
        (rule.id, candidate.parameter, item.measure)
        for rule in default_rules()
        for candidate in rule.candidates
        for item in candidate.signature
        if item.measure not in MEASURES
    ]

    assert unknown == []


def test_every_signature_says_which_way_the_measure_should_move() -> None:
    wrong = [
        (rule.id, candidate.parameter, item.measure, item.direction)
        for rule in default_rules()
        for candidate in rule.candidates
        for item in candidate.signature
        if item.direction not in DIRECTIONS
    ]

    assert wrong == []
