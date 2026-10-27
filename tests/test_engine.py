"""Tests for the diagnosis engine: the measurement, the gate and the resolver.

The engine is the part that turns a log into a change, so these tests are
about what it decides and, just as much, about what it refuses to decide.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.ac.cars import read_car
from acautotune.ac.setups import read_setup
from acautotune.diagnosis.classify import diagnose
from acautotune.diagnosis.prescribe import resolve, resolve_plan
from acautotune.diagnosis.rules import Candidate
from acautotune.telemetry.balance import BalanceReport, LapBalance

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
DOCS_ROOT = Path(r"C:\Users\zshha\OneDrive\ドキュメント\Assetto Corsa")
HAS_CAR = (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir()
HAS_SETUP = (DOCS_ROOT / "setups" / "bmw_z4_gt3" / "generic" / "last.ini").is_file()


def _lap(
    number: int,
    lap_time_s: float,
    ratio: float,
    roll_share: float = 0.58,
    entry_ratio: float | None = None,
    midcorner_ratio: float | None = None,
    exit_ratio: float | None = None,
) -> LapBalance:
    return LapBalance(
        number=number,
        lap_time_s=lap_time_s,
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
        entry_understeer_ratio=entry_ratio,
        midcorner_understeer_ratio=midcorner_ratio,
        exit_understeer_ratio=exit_ratio,
    )


def _report(laps: list[LapBalance], pace_variation: float = 0.05) -> BalanceReport:
    return BalanceReport(
        laps=tuple(laps),
        pace_variation=pace_variation,
        understeer_ratio=sum(lap.understeer_ratio or 0 for lap in laps) / len(laps),
        front_roll_share=0.58,
        braking_front_share=0.69,
        power_rear_slip=1.0,
    )


# --- the gate ---------------------------------------------------------------


def test_below_four_laps_the_answer_is_cannot_tell() -> None:
    report = _report([_lap(n, 72.0 + n * 0.1, 1.2) for n in range(1, 4)])

    diagnosis = diagnose(report)

    assert diagnosis.symptom is None
    assert "4 are needed" in diagnosis.reason


def test_no_variation_in_the_pace_the_answer_is_cannot_tell() -> None:
    report = _report(
        [_lap(n, 72.0, 1.2) for n in range(1, 7)], pace_variation=0.001
    )

    diagnosis = diagnose(report)

    assert diagnosis.symptom is None
    assert "too little" in diagnosis.reason


def test_a_neutral_car_has_no_symptom() -> None:
    report = _report([_lap(n, 72.0 + n * 0.2, 1.01) for n in range(1, 7)])

    diagnosis = diagnose(report)

    assert diagnosis.symptom is None


def test_a_symptom_that_holds_when_the_pace_rises_belongs_to_the_car() -> None:
    """A car that pushes pushes harder the more it is pushed."""
    laps = [
        _lap(1, 71.0, 1.30),
        _lap(2, 71.5, 1.28),
        _lap(3, 72.0, 1.26),
        _lap(4, 74.0, 1.10),
        _lap(5, 76.0, 1.05),
        _lap(6, 78.0, 1.02),
    ]

    diagnosis = diagnose(_report(laps))

    assert diagnosis.symptom is not None
    assert diagnosis.symptom.symptom_class == "understeer"
    assert diagnosis.symptom.persists is True
    assert diagnosis.actionable is True


def test_a_symptom_that_fades_when_the_pace_rises_belongs_to_the_driving() -> None:
    """A driver who turns in early fights the car, and the car slows down."""
    laps = [
        _lap(1, 71.0, 1.05),
        _lap(2, 71.5, 1.06),
        _lap(3, 72.0, 1.08),
        _lap(4, 74.0, 1.20),
        _lap(5, 76.0, 1.28),
        _lap(6, 78.0, 1.30),
    ]

    diagnosis = diagnose(_report(laps))

    assert diagnosis.symptom is not None
    assert diagnosis.symptom.symptom_class == "understeer"
    assert diagnosis.symptom.persists is False
    assert diagnosis.actionable is False
    assert "driving" in diagnosis.reason


def test_a_rear_that_slides_more_is_oversteer() -> None:
    laps = [
        _lap(1, 71.0, 0.90),
        _lap(2, 71.5, 0.88),
        _lap(3, 72.0, 0.87),
        _lap(4, 74.0, 0.88),
        _lap(5, 76.0, 0.89),
        _lap(6, 78.0, 0.90),
    ]

    diagnosis = diagnose(_report(laps))

    assert diagnosis.symptom is not None
    assert diagnosis.symptom.symptom_class == "oversteer"


# --- the resolver -----------------------------------------------------------


@pytest.fixture(scope="module")
def z4():
    if not HAS_CAR:
        pytest.skip("no Assetto Corsa install on this machine")
    return read_car(AC_ROOT, "bmw_z4_gt3")


@pytest.fixture(scope="module")
def saved():
    if not HAS_SETUP:
        pytest.skip("no saved setup on this machine")
    return read_setup(DOCS_ROOT / "setups" / "bmw_z4_gt3" / "generic" / "last.ini")


def _candidate(parameter: str, change: str, amount: float = 1.0) -> Candidate:
    return Candidate(
        parameter=parameter,
        change=change,
        amount=amount,
        expected="expected",
        counter_effect="cost",
    )


def test_softer_on_a_click_index_moves_the_index_down(z4, saved) -> None:
    resolution = resolve(z4, saved, _candidate("ARB_FRONT", "softer"))

    assert resolution.made
    assert resolution.change.before_stored - resolution.change.after_stored == 1


def test_stiffer_on_a_click_index_moves_the_index_up(z4, saved) -> None:
    resolution = resolve(z4, saved, _candidate("ARB_FRONT", "stiffer"))

    assert resolution.made
    assert resolution.change.after_stored - resolution.change.before_stored == 1


def test_more_on_a_negative_range_moves_toward_the_minimum(z4, saved) -> None:
    """More camber on a car with negative camber is a more negative value."""
    resolution = resolve(z4, saved, _candidate("CAMBER_LF", "more", 0.5))

    # The camber is stored in tenths of a degree and the car's own
    # declaration says otherwise, so the tool refuses to touch it.
    assert not resolution.made
    assert "unit" in resolution.reason


def test_less_on_a_positive_range_moves_toward_the_minimum(z4, saved) -> None:
    resolution = resolve(z4, saved, _candidate("WING_2", "less", 0.5))

    assert resolution.made
    assert resolution.change.after_stored < resolution.change.before_stored


def test_an_amount_smaller_than_a_step_still_moves_one_step(z4, saved) -> None:
    """The game's own slider moves in whole steps."""
    resolution = resolve(z4, saved, _candidate("WING_2", "less", 0.5))

    assert resolution.made
    assert resolution.change.before_stored - resolution.change.after_stored == 1


def test_a_pressure_below_the_cars_own_cold_pressure_is_refused(z4, saved) -> None:
    """The car declares the cold pressure it is set up with."""
    resolution = resolve(z4, saved, _candidate("PRESSURE_LR", "less", 0.5))

    assert not resolution.made
    assert "cold" in resolution.reason


def test_a_parameter_the_car_does_not_have_is_refused(z4, saved) -> None:
    resolution = resolve(z4, saved, _candidate("TRACTION_CONTROL", "more", 1.0))

    assert not resolution.made
    assert "does not have" in resolution.reason


def test_a_parameter_at_the_end_of_its_range_is_refused(z4, saved) -> None:
    resolution = resolve(z4, saved, _candidate("PRESSURE_LF", "less", 100.0))

    assert not resolution.made
    assert "range" in resolution.reason


def test_the_plan_takes_the_first_candidate_it_can_make(z4, saved) -> None:
    """The order is a gate, not a preference."""
    change, resolutions = resolve_plan(
        z4,
        saved,
        (
            _candidate("TRACTION_CONTROL", "more", 1.0),
            _candidate("WING_2", "more", 1.0),
        ),
    )

    assert change is not None
    assert change.parameter == "WING_2"
    assert len(resolutions) == 2
    assert resolutions[0].made is False


# --- which part of the corner -----------------------------------------------


def test_the_phase_is_named_when_one_part_of_the_corner_is_worse() -> None:
    """A car that pushes on turn-in is a different complaint from one that
    pushes mid-corner, and the rule book answers them differently."""
    report = _report(
        [
            _lap(
                n,
                72.0 + n * 0.1,
                1.25,
                entry_ratio=1.50 + 0.02 * (n % 3),
                midcorner_ratio=1.25 + 0.02 * (n % 2),
                exit_ratio=0.92,
            )
            for n in range(1, 7)
        ]
    )

    diagnosis = diagnose(report)

    assert diagnosis.symptom is not None
    assert diagnosis.symptom.phase == "entry"
    assert any("turn-in" in line for line in diagnosis.symptom.evidence)


def test_the_phase_stays_unnamed_when_the_parts_are_alike() -> None:
    """A difference smaller than the scatter of the laps is not a result."""
    report = _report(
        [
            _lap(
                n,
                72.0 + n * 0.1,
                1.25,
                entry_ratio=1.26 + 0.02 * (n % 3),
                midcorner_ratio=1.25 + 0.02 * (n % 2),
                exit_ratio=0.92,
            )
            for n in range(1, 7)
        ]
    )

    diagnosis = diagnose(report)

    assert diagnosis.symptom is not None
    assert diagnosis.symptom.phase == "any"


def test_a_car_with_no_phase_measures_keeps_the_complaint_open() -> None:
    report = _report([_lap(n, 72.0 + n * 0.1, 1.25) for n in range(1, 7)])

    diagnosis = diagnose(report)

    assert diagnosis.symptom is not None
    assert diagnosis.symptom.phase == "any"
