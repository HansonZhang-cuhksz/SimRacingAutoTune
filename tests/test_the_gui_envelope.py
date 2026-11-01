"""The one-click optimize builds the certificate envelope before it drives.

The envelope is what upgrades a run from best_measured to certified. The
worker builds it from the evidence on disk first, and only a fresh, validated
envelope is handed to the run: a stale file from an older evidence pile is
never picked up by accident.
"""

from __future__ import annotations

from pathlib import Path

from acautotune.web import worker


class _Paths:
    install_root = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
    documents_root = Path.home() / "Documents" / "Assetto Corsa"
    content_manager = None


def test_a_validated_envelope_is_handed_to_the_run(monkeypatch):
    seen = {}

    def fake_cmd_envelope(args):
        seen.update(vars(args))
        return 0

    monkeypatch.setattr("acautotune.cli.cmd_envelope", fake_cmd_envelope)

    found = worker._build_the_envelope(_Paths(), "bmw_z4_gt3", "magione")

    assert found is not None
    assert found.name == "bmw_z4_gt3__magione.json"
    assert found.parent.name == "envelopes"
    assert seen["car"] == "bmw_z4_gt3"
    assert seen["track"] == "magione"
    assert seen["driver"] == "project_reference_ai"
    assert seen["bound_noise"] == 0.0
    assert seen["no_sweeps"] is False


def test_a_refused_envelope_means_the_run_goes_without(monkeypatch):
    def fake_cmd_envelope(args):
        return 1

    monkeypatch.setattr("acautotune.cli.cmd_envelope", fake_cmd_envelope)

    assert worker._build_the_envelope(_Paths(), "bmw_z4_gt3", "magione") is None


def test_the_one_click_domain_is_the_first_stage_of_the_tuning_order(monkeypatch):
    """The button is for a driver with no opinion, so it does what the hard
    order says first. It also makes the button work on a real car, whose
    whole declared domain cannot be built while some units are unreadable."""
    from acautotune.ac.cars import CarSpec, SetupParameter

    def parameter(key: str) -> SetupParameter:
        return SetupParameter(
            key=key,
            name=key,
            tab="test",
            minimum=0.0,
            maximum=10.0,
            step=1.0,
            show_clicks=0,
            help_key="",
        )

    spec = CarSpec(
        car_id="test_car",
        root=Path("."),
        parameters={
            "PRESSURE_LF": parameter("PRESSURE_LF"),
            "PRESSURE_RF": parameter("PRESSURE_RF"),
            "SPRING_RATE_LF": parameter("SPRING_RATE_LF"),
            "CAMBER_LF": parameter("CAMBER_LF"),
        },
        compounds=(),
        source="test",
    )
    monkeypatch.setattr("acautotune.ac.cars.read_car", lambda root, car: spec)

    domain = worker._first_stage_domain("test_car", _Paths())

    assert domain == "PRESSURE_LF,PRESSURE_RF"
