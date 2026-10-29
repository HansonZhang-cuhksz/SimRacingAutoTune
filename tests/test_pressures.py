"""What the pressure the tyres ran at is, per corner.

The pressure sweep exists to measure a law: how the grip the tyre makes
depends on the pressure it ran at. The law is per corner, because the front
tyres and the rear tyres carry different loads through the same corner, so a
single average over the axle would be a number that fits no corner.

These are checked against the real log of 27 October, where the bridge wrote
the dynamic pressure of all four tyres at fifty hertz.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from acautotune.optimization.grip import pressures_of
from acautotune.telemetry.ingest import read_log

ROOT = Path(__file__).resolve().parents[1]
FULL_LOG = ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"

pytestmark = pytest.mark.skipif(
    not FULL_LOG.is_file(), reason="the recorded log is not on this machine"
)


@pytest.fixture(scope="module")
def log():
    return read_log(FULL_LOG)


def test_every_corner_is_read(log) -> None:
    """Four corners, and the front pair differs from the rear pair."""
    pressures, samples = pressures_of(log)

    assert samples == len(pressures)
    assert samples > 0
    # every row holds four corners, in the front-left, front-right,
    # rear-left, rear-right order
    assert all(len(row) == 4 for row in pressures)
    front = [row[0] for row in pressures]
    rear = [row[2] for row in pressures]
    assert sum(front) / len(front) != pytest.approx(sum(rear) / len(rear))


def test_a_log_without_the_channels_gives_nothing(tmp_path: Path) -> None:
    """A log the bridge wrote before the pressure channels were added is not
    an error; it is a log with nothing in it."""
    target = tmp_path / "cut.csv"
    lines = FULL_LOG.read_text(encoding="utf-8", errors="replace").splitlines()[:200]
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    # drop the pressure columns so the log carries none of them
    header = lines[0].split(",")
    keep = [i for i, name in enumerate(header) if not name.startswith("dynamic_pressure")]
    trimmed = [",".join(line.split(",")[i] for i in keep) for line in lines]
    target.write_text("\n".join(trimmed) + "\n", encoding="utf-8", newline="\n")

    pressures, samples = pressures_of(read_log(target))

    assert pressures == ()
    assert samples == 0


def test_the_pressures_are_kept_in_the_atlas(tmp_path: Path) -> None:
    """A sweep that measured the pressures has to keep them.

    The law the sweep looks for is per corner, and it is the next run's
    question to answer. A measurement that is not kept is a measurement that
    has to be made again.
    """
    from acautotune.diagnosis.atlas import Atlas, SweepRecord, Swept

    path = tmp_path / "atlas.json"
    atlas = Atlas.load(path)
    atlas.record_sweep(
        SweepRecord(
            car_id="bmw_z4_gt3",
            track_id="magione",
            parameter="PRESSURE_LF",
            measured_at="2026-10-29T10:00:00",
            points=(
                Swept(
                    value=27.0,
                    best_lap_s=71.5,
                    laps=8,
                    pressures=((26.9, 27.1, 28.0, 28.2), (27.0, 27.0, 28.1, 28.3)),
                    pressures_samples=2,
                ),
            ),
        )
    )

    again = Atlas.load(path)
    point = again.sweeps[0].points[0]
    assert point.pressures == ((26.9, 27.1, 28.0, 28.2), (27.0, 27.0, 28.1, 28.3))
    assert point.pressures_samples == 2
