"""The unit a saved file holds, derived from the car's own declaration.

Some cars write a value in a finer unit than their `setup.ini` declares:
measured on this machine, four cambers are tenths of a degree and the car's
measured static camber agrees. The factor is derived, never listed, and only
where exactly one whole power of ten reconciles every value of the family —
because guessing here writes a wrong value into a car.
"""

from __future__ import annotations

import pytest

from acautotune.ac.cars import SetupParameter, derive_stored_scale, scaled, unscaled


def _camber() -> SetupParameter:
    return SetupParameter(
        key="CAMBER_LF",
        name="CAMBER_LF",
        tab="ALIGNMENT",
        minimum=-5.0,
        maximum=-0.5,
        step=1.0,
        show_clicks=0,
        help_key="",
    )


def _damper() -> SetupParameter:
    return SetupParameter(
        key="DAMP_FAST_REBOUND_LF",
        name="DAMP_FAST_REBOUND_LF",
        tab="DAMPERS",
        minimum=4484.0,
        maximum=6200.0,
        step=143.0,
        show_clicks=1,
        help_key="",
    )


def test_tenths_of_a_degree_are_derived_from_the_parents_calves():
    """The Z4 GT3's own values: -27 and -13 are -2.7 and -1.3 degrees."""
    scale = derive_stored_scale(_camber(), [-27.0, -13.0])

    assert scale == pytest.approx(0.1)
    assert -27.0 * scale == pytest.approx(-2.7)


def test_a_single_value_still_resolves_when_it_is_the_only_evidence():
    assert derive_stored_scale(_camber(), [-27.0]) == pytest.approx(0.1)


def test_a_value_already_inside_the_declaration_derives_nothing():
    """The file says what it holds, so there is nothing to reconcile."""
    assert derive_stored_scale(_camber(), [-2.7]) is None


def test_nothing_is_derived_when_no_power_of_ten_works():
    """The fast dampers on this machine: 38 against 4484..6200, legal in
    neither representation. No factor is invented for them."""
    assert derive_stored_scale(_damper(), [38.0, 22.0]) is None


def test_the_smallest_correction_wins_when_several_factors_fit():
    """A declaration that spans zero stays satisfied however far a value is
    divided: -13 is inside -3..0.5 after dividing by ten, a hundred or a
    thousand. A file out by a thousand when ten explains it is not an
    explanation worth having, so the factor nearest one is taken."""
    assert derive_stored_scale(_camber(), [-13.0]) == pytest.approx(0.1)
    wide = SetupParameter(
        key="ANY",
        name="ANY",
        tab="TEST",
        minimum=-1000.0,
        maximum=1000.0,
        step=1.0,
        show_clicks=0,
        help_key="",
    )
    # Both 0.1 and 0.01 bring this inside; the nearer one is chosen.
    assert derive_stored_scale(wide, [50_000.0]) == pytest.approx(0.01)


def test_one_legal_value_and_one_illegal_value_derives_nothing():
    """A family that is half in and half out of its declaration is not a
    unit problem, and treating it as one would move the legal half too."""
    assert derive_stored_scale(_camber(), [-2.7, -27.0]) is None


def test_no_values_derives_nothing():
    assert derive_stored_scale(_camber(), []) is None


def test_the_conversion_is_exact_for_every_value_a_camber_can_hold():
    """The float round trip is not exact: `-48 * 0.1` divided back gives
    `-48.00000000000001`, and a value like that written into a setup file is
    a different value to the game. The conversion is done in decimal."""
    for stored in range(-50, 0):
        declared = scaled(float(stored), 0.1)
        assert declared == pytest.approx(stored / 10.0)
        assert unscaled(declared, 0.1) == stored


def test_the_conversion_holds_for_a_hundredth_scale_too():
    for stored in range(-500, 0):
        assert unscaled(scaled(float(stored), 0.01), 0.01) == stored
