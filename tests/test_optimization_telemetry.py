import pytest

from acautotune.optimization.telemetry import measurement_from_session
from acautotune.optimization.search import SearchSpaceError, SetupPoint


def test_session_measurement_requires_four_steady_laps(monkeypatch):
    monkeypatch.setattr(
        "acautotune.optimization.telemetry.steady_laps",
        lambda _session: (70.0, 69.8, 69.9),
    )
    with pytest.raises(SearchSpaceError, match="at least 4 steady laps"):
        measurement_from_session(SetupPoint((0.0,)), object())
