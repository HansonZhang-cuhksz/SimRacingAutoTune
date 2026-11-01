"""The optimize command's --envelope flag: the same head start the page gets.

With the flag, optimize builds the sensitivity envelope from the evidence on
disk before driving and certifies with it when it validates. A named
--sensitivity-file always wins; a refused build is not an error, the run
just reports best_measured.
"""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path

from acautotune import cli


def _args(**overrides):
    base = dict(
        install=r"C:\SteamLibrary\steamapps\common\assettocorsa",
        documents=str(Path.home() / "Documents" / "Assetto Corsa"),
        content_manager=None,
        car="bmw_z4_gt3",
        track="magione",
        parameters="",
        bound_noise=0.0,
        envelope=True,
    )
    base.update(overrides)
    return Namespace(**base)


def test_the_flag_builds_the_envelope_and_names_its_path(monkeypatch):
    seen = {}

    def fake_cmd_envelope(args):
        seen.update(vars(args))
        return 0

    monkeypatch.setattr(cli, "cmd_envelope", fake_cmd_envelope)

    found = cli._envelope_before_the_run(_args())

    assert found is not None
    assert found.endswith(r"var\envelopes\bmw_z4_gt3__magione.json")
    assert seen["car"] == "bmw_z4_gt3"
    assert seen["track"] == "magione"
    assert seen["driver"] == "project_reference_ai"
    assert seen["bound_noise"] == 0.0
    assert seen["no_sweeps"] is False


def test_without_the_flag_nothing_is_built(monkeypatch):
    def fake_cmd_envelope(args):
        raise AssertionError("cmd_envelope must not be called without the flag")

    monkeypatch.setattr(cli, "cmd_envelope", fake_cmd_envelope)

    assert cli._envelope_before_the_run(_args(envelope=False)) is None


def test_a_refused_build_means_the_run_goes_without(monkeypatch):
    def fake_cmd_envelope(args):
        return 1

    monkeypatch.setattr(cli, "cmd_envelope", fake_cmd_envelope)

    assert cli._envelope_before_the_run(_args()) is None
