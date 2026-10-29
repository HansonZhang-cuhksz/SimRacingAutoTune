"""Comparing the pace of two rounds of the same car.

The pace is the measure that can see a change the behaviour cannot: measured
on this machine, the understeer ratio at the entry of the corners scatters by
about 0.03 from lap to lap, while a click of toe moves it by about 0.014, and
the pace the car keeps over a lap does not scatter like that.

What is stood in for: the game. What is real: the comparison, and the numbers
it is made on. The laps used here are the ones measured on this machine on 29
October, from two rounds of the same car on the same track.
"""

from __future__ import annotations

import pytest

from acautotune.diagnosis import pace
from acautotune.telemetry.features import Lap, SessionAnalysis

#: The eight laps of the first round: the lap out of the pits, then seven.
FIRST_ROUND = (80.074, 71.749, 71.718, 71.734, 71.713, 71.758, 71.686, 71.744)

#: The first eight laps of the second round, which followed a change of the
#: toe on the left front.
SECOND_ROUND = (81.414, 71.770, 71.731, 71.682, 71.612, 71.656, 71.618, 71.687)


def _session(times: tuple[float, ...]) -> SessionAnalysis:
    """A session of the given laps, the game's own counter numbering them."""
    laps = tuple(
        Lap(
            number=index,
            start_s=0.0,
            end_s=0.0,
            start_row=0,
            end_row=0,
            lap_time_s=time,
            measured_lap_time_s=time,
            official_lap_time_s=time,
            counted_by_game=True,
            game_lap_number=index,
            invalidated=False,
            max_lat_g=1.0,
            max_brake_g=1.0,
            impact_events=0,
            wheel_lift_events=0,
            kerb_events=0,
            mean_speed_kmh=100.0,
            max_speed_kmh=200.0,
            accel_ms2=1.0,
            full_throttle_s=1.0,
            braking_s=1.0,
            min_ride_height_front_m=0.05,
            min_ride_height_rear_m=0.05,
            bottoming_events=0,
            mean_rake_m=0.0,
            dive_under_braking_m=0.0,
            squat_under_braking_m=0.0,
            slip_p90_raw=None,
        )
        for index, time in enumerate(times, start=1)
    )
    return SessionAnalysis(laps=laps, corner_channel_notes=(), duration_s=0.0)


def test_the_lap_out_of_the_pits_is_left_out() -> None:
    """The first lap of a session is a run down the lane and a lap.

    Measured: 80.074 s against a lap time of 71.7 s, in every round. It is not
    a lap of the car on the track and it must not be compared with one.
    """
    session = _session(FIRST_ROUND)

    laps = pace._steady_laps(session)

    assert laps[0] == pytest.approx(71.749)
    assert 80.074 not in laps


def test_a_gain_the_behaviour_cannot_see_is_a_result() -> None:
    """The change was worth about fifty thousandths of a second a lap.

    The rounds' own laps: seven each, and the second round was quicker by
    0.049 s. The driving alone moves it by 0.043 s, so the gain clears the
    bar.
    """
    before = _session(FIRST_ROUND)
    after = _session(SECOND_ROUND)

    compared = pace.compare(before, after)

    assert compared is not None
    assert compared.difference_s == pytest.approx(-0.0492, abs=0.002)
    assert compared.is_a_gain is True
    assert compared.is_a_loss is False
    assert compared.is_a_result is True
    assert "quicker" in compared.reason()


def test_a_difference_the_driving_could_have_made_is_not_a_result() -> None:
    """Two rounds that differ by nothing are not a result."""
    before = _session(FIRST_ROUND)
    after = _session(FIRST_ROUND)

    compared = pace.compare(before, after)

    assert compared is not None
    assert compared.difference_s == pytest.approx(0.0)
    assert compared.is_a_result is False
    assert compared.is_a_gain is False
    assert "says nothing" in compared.reason()


def test_a_loss_the_driving_could_have_made_is_not_a_loss() -> None:
    """A round that was a little slower is not a loss to act on."""
    before = _session(FIRST_ROUND)
    slower = tuple(time + 0.01 for time in FIRST_ROUND)
    after = _session(slower)

    compared = pace.compare(before, after)

    assert compared is not None
    assert compared.is_a_loss is False
    assert compared.is_a_result is False


def test_one_lap_in_each_round_is_nothing_to_compare() -> None:
    """A round with a single lap has no spread to measure."""
    before = _session((71.7,))
    after = _session((71.6,))

    assert pace.compare(before, after) is None


def test_a_lap_the_game_did_not_count_is_not_a_lap() -> None:
    """The features layer leaves those out, and this does not bring them back."""
    session = _session(FIRST_ROUND)
    laps = list(session.laps)
    laps[2] = Lap(**{**laps[2].__dict__, "counted_by_game": False})
    uncounted = SessionAnalysis(
        laps=tuple(laps), corner_channel_notes=(), duration_s=0.0
    )

    assert len(pace._steady_laps(uncounted)) == 6
