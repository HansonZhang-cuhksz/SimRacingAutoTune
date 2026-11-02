import pytest

from acautotune.optimization.search import SearchSpaceError, SetupPoint
from acautotune.optimization.telemetry import measurement_from_session


def test_session_measurement_requires_four_steady_laps(monkeypatch):
    monkeypatch.setattr(
        "acautotune.optimization.telemetry.steady_laps",
        lambda _session: (70.0, 69.8, 69.9),
    )
    with pytest.raises(SearchSpaceError, match="at least 4 steady laps"):
        measurement_from_session(SetupPoint((0.0,)), object())


def test_road_car_hairpin_laps_are_steady_laps() -> None:
    from acautotune.diagnosis.pace import steady_laps
    from acautotune.telemetry.features import Lap, SessionAnalysis

    # 5 laps where hairpin corners drop below 60 km/h but remain above 30 km/h
    laps = tuple(
        Lap(
            number=i,
            start_s=0.0,
            end_s=90.0,
            start_row=0,
            end_row=100,
            lap_time_s=91.5,
            measured_lap_time_s=91.5,
            official_lap_time_s=91.5,
            counted_by_game=True,
            game_lap_number=i,
            invalidated=False,
            max_lat_g=1.0,
            max_brake_g=1.0,
            impact_events=0,
            wheel_lift_events=0,
            kerb_events=0,
            mean_speed_kmh=90.0,
            max_speed_kmh=170.0,
            accel_ms2=1.0,
            full_throttle_s=10.0,
            braking_s=5.0,
            min_ride_height_front_m=0.05,
            min_ride_height_rear_m=0.05,
            bottoming_events=0,
            mean_rake_m=0.0,
            dive_under_braking_m=0.0,
            squat_under_braking_m=0.0,
            slip_p90_raw=None,
            seconds_below_racing_speed=0.0,
        )
        for i in range(1, 6)
    )
    session = SessionAnalysis(laps=laps, corner_channel_notes=(), duration_s=450.0)
    steady = steady_laps(session)
    assert len(steady) == 4
    measurement = measurement_from_session(SetupPoint((0.0,)), session)
    assert measurement.laps == 4
