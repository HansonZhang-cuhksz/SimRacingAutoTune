"""Tests for telemetry root folder discovery and channel synchronization."""

from __future__ import annotations

from pathlib import Path

from acautotune.cli import _telemetry_folder
from acautotune.paths import telemetry_root
from acautotune.reference import channel


def test_telemetry_root_reads_configured_output_dir_from_game_bridge(tmp_path: Path) -> None:
    install_root = tmp_path / "assettocorsa"
    bridge_dir = install_root / "apps" / "python" / "actelemetry"
    bridge_dir.mkdir(parents=True)
    custom_telemetry = tmp_path / "custom_telemetry_dir"
    custom_telemetry.mkdir()

    config_ini = bridge_dir / "config.ini"
    config_ini.write_text(f"output_dir = {custom_telemetry}\nsample_hz = 50\n", encoding="utf-8")

    discovered = telemetry_root(install_root=install_root)
    assert discovered == custom_telemetry


def test_telemetry_root_falls_back_when_config_is_missing(tmp_path: Path) -> None:
    install_root = tmp_path / "assettocorsa"
    install_root.mkdir()

    discovered = telemetry_root(install_root=install_root)
    assert discovered.is_dir()


def test_telemetry_folder_syncs_channel_files(tmp_path: Path, monkeypatch) -> None:
    fake_telemetry = tmp_path / "synced_telemetry"
    fake_telemetry.mkdir()

    monkeypatch.setattr("acautotune.paths.telemetry_root", lambda *args, **kwargs: fake_telemetry)

    resolved = _telemetry_folder()
    assert resolved == fake_telemetry
    assert channel.DRIVE_FILE == fake_telemetry / "drive.txt"
    assert channel.SETUP_FILE == fake_telemetry / "setup.txt"
    assert channel.CHANNEL_FILE == fake_telemetry / "controls.txt"
