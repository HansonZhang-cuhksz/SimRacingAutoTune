"""Tests for reading the telemetry log the in-game bridge writes."""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.telemetry.ingest import TelemetryError, list_logs, read_log


def _write_log(folder: Path, rows: int = 5, rate: float = 50.0) -> Path:
    path = folder / "ac-20260101-120000.csv"
    lines = ["time_s,speed_kmh,gas,brake,load_FL,load_FR,load_RL,load_RR"]
    for index in range(rows):
        time_s = index / rate
        lines.append(
            f"{time_s:.3f},{100 + index:.4f},0.5000,0.0000,"
            f"{3000 + index:.4f},{2990 + index:.4f},{3010 + index:.4f},{3005 + index:.4f}"
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.with_suffix(".meta").write_text(
        f"min_height_m=0.0412\nsample_hz={rate}\ncolumns=8\n", encoding="utf-8"
    )
    return path


def test_reads_a_log(tmp_path: Path) -> None:
    path = _write_log(tmp_path)
    log = read_log(path)
    assert log.columns[0] == "time_s"
    assert log.has("load_FL")
    assert len(log.rows) == 5
    assert log.column("load_FL")[0] == pytest.approx(3000.0)


def test_reads_the_sidecar_settings(tmp_path: Path) -> None:
    log = read_log(_write_log(tmp_path))
    assert log.min_height_m == pytest.approx(0.0412)
    assert log.meta["sample_hz"] == "50.0"


def test_computes_the_duration_and_the_rate(tmp_path: Path) -> None:
    log = read_log(_write_log(tmp_path, rows=11, rate=50.0))
    assert log.duration_s == pytest.approx(0.2)
    assert log.sample_hz == pytest.approx(50.0, rel=0.01)


def test_an_empty_cell_becomes_missing_rather_than_zero(tmp_path: Path) -> None:
    """A missing reading is not a reading of zero."""
    path = tmp_path / "ac-x.csv"
    path.write_text("time_s,speed_kmh\n0.000,100.0\n0.020,\n", encoding="utf-8")
    log = read_log(path)
    assert log.column("speed_kmh")[1] is None


def test_an_unknown_channel_says_what_is_available(tmp_path: Path) -> None:
    log = read_log(_write_log(tmp_path))
    with pytest.raises(TelemetryError, match="has no channel"):
        log.column("not_a_channel")


def test_an_empty_file_is_an_error_not_an_empty_table(tmp_path: Path) -> None:
    path = tmp_path / "ac-empty.csv"
    path.write_text("", encoding="utf-8")
    with pytest.raises(TelemetryError, match="empty"):
        read_log(path)


def test_a_missing_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(TelemetryError, match="no telemetry log"):
        read_log(tmp_path / "nope.csv")


def test_a_mislabelled_file_is_refused(tmp_path: Path) -> None:
    """A row that does not match the header means the file cannot be read."""
    path = tmp_path / "ac-broken.csv"
    path.write_text(
        "time_s,speed_kmh,gas\n0.000,100.0,0.5\n0.020,101.0\n0.040,102.0,0.5\n",
        encoding="utf-8",
    )
    with pytest.raises(TelemetryError, match="mislabelled"):
        read_log(path)


def test_the_last_line_of_a_log_still_being_written_is_dropped(tmp_path: Path) -> None:
    """A log that is growing can be caught part way through a line."""
    path = tmp_path / "ac-live.csv"
    path.write_text(
        "time_s,speed_kmh,gas\n0.000,100.0,0.5\n0.020,101.0,0.5\n0.040,102.0",
        encoding="utf-8",
    )
    log = read_log(path)
    assert len(log.rows) == 2
    assert log.column("speed_kmh") == [100.0, 101.0]


def test_lists_the_logs_in_a_folder(tmp_path: Path) -> None:
    _write_log(tmp_path)
    (tmp_path / "ac-20260102-120000.csv").write_text("time_s\n0.0\n", encoding="utf-8")
    found = list_logs(tmp_path)
    assert [path.name for path in found] == [
        "ac-20260101-120000.csv",
        "ac-20260102-120000.csv",
    ]


def test_a_folder_that_does_not_exist_lists_nothing(tmp_path: Path) -> None:
    assert list_logs(tmp_path / "missing") == []
