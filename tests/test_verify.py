"""Tests for checking a prescription against what the car did."""

from __future__ import annotations

import pytest

from acautotune.diagnosis.rules import Signature
from acautotune.diagnosis.verify import (
    CONFIRMED,
    FALSIFIED,
    PARTLY,
    UNCLEAR,
    verify,
)
from acautotune.telemetry.balance import BalanceReport, LapBalance

SIGNATURE = (Signature(measure="understeer_ratio", direction="falls"),)

TWO_MEASURES = (
    Signature(measure="understeer_ratio", direction="falls"),
    Signature(measure="front_roll_share", direction="falls"),
)


def _lap(number: int, time_s: float, ratio: float, roll_share: float = 0.58) -> LapBalance:
    return LapBalance(
        number=number,
        lap_time_s=time_s,
        understeer_ratio=ratio,
        front_slip=ratio,
        rear_slip=1.0,
        front_roll_share=roll_share,
        braking_front_share=0.69,
        braking_front_slip=ratio,
        braking_rear_slip=1.0,
        power_rear_slip=1.0,
        bottoming_events=0,
        corner_samples=1200,
        clean_samples=2800,
    )


def _report(ratios: list[float], roll_share: float = 0.58) -> BalanceReport:
    laps = tuple(
        _lap(index, 72.0 + index * 0.1, ratio, roll_share)
        for index, ratio in enumerate(ratios, 1)
    )
    return BalanceReport(
        laps=laps,
        pace_variation=0.05,
        understeer_ratio=sum(ratios) / len(ratios),
        front_roll_share=roll_share,
        braking_front_share=0.69,
        power_rear_slip=1.0,
    )


def test_a_measure_that_moved_as_predicted_confirms_the_prescription() -> None:
    before = _report([1.20, 1.21, 1.19, 1.20, 1.20, 1.21])
    after = _report([1.10, 1.11, 1.09, 1.10, 1.10, 1.11])

    result = verify(before, after, SIGNATURE)

    assert result.verdict == CONFIRMED
    assert result.measurements[0].before == pytest.approx(1.20, abs=0.01)
    assert result.measurements[0].after == pytest.approx(1.10, abs=0.01)


def test_a_measure_that_moved_the_other_way_falsifies_the_prescription() -> None:
    before = _report([1.20, 1.21, 1.19, 1.20, 1.20, 1.21])
    after = _report([1.30, 1.31, 1.29, 1.30, 1.30, 1.31])

    result = verify(before, after, SIGNATURE)

    assert result.verdict == FALSIFIED
    assert "other way" in result.reason


def test_a_change_that_did_nothing_is_unclear() -> None:
    before = _report([1.20, 1.21, 1.19, 1.20, 1.20, 1.21])
    after = _report([1.20, 1.21, 1.19, 1.20, 1.20, 1.21])

    result = verify(before, after, SIGNATURE)

    assert result.verdict == UNCLEAR


def test_a_rule_with_no_measurable_claim_cannot_be_checked() -> None:
    before = _report([1.20, 1.21, 1.19, 1.20, 1.20, 1.21])
    after = _report([1.10, 1.11, 1.09, 1.10, 1.10, 1.11])

    result = verify(before, after, ())

    assert result.verdict == UNCLEAR
    assert "no claim" in result.reason


def test_the_scatter_of_the_car_decides_what_counts_as_a_result() -> None:
    """A difference the car could have produced on its own is not a result."""
    noisy_before = _report([1.20, 1.05, 1.35, 1.15, 1.25, 1.10])
    noisy_after = _report([1.19, 1.06, 1.34, 1.16, 1.24, 1.11])

    result = verify(noisy_before, noisy_after, SIGNATURE)

    assert result.verdict == UNCLEAR


def test_a_rule_that_only_half_holds_is_partly_confirmed() -> None:
    """A measure that stayed quiet does not make the rule confirmed.

    The front's share of the roll is the mechanism; the understeer ratio is
    the symptom. When the mechanism moved and the symptom did not, the rule
    has not been confirmed, and the atlas must not remember it as though it
    had.
    """
    before = _report([1.20, 1.21, 1.19, 1.20, 1.20, 1.21], roll_share=0.58)
    after = _report([1.10, 1.11, 1.09, 1.10, 1.10, 1.11], roll_share=0.58)

    result = verify(before, after, TWO_MEASURES)

    assert result.verdict == PARTLY
    assert "front_roll_share" in result.reason
    assert not result.confirmed
    assert not result.falsified


def test_a_rule_that_holds_for_every_measure_is_confirmed() -> None:
    before = _report([1.20, 1.21, 1.19, 1.20, 1.20, 1.21], roll_share=0.581)
    after = _report([1.10, 1.11, 1.09, 1.10, 1.10, 1.11], roll_share=0.574)

    result = verify(before, after, TWO_MEASURES)

    assert result.verdict == CONFIRMED
    assert result.confirmed
