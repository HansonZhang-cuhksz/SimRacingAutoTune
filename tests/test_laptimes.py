"""Tests for the lap-time records Assetto Corsa keeps."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from acautotune.ac.laptimes import (
    driver_laps,
    list_sessions,
    pace_variability,
    read_personal_bests,
    read_session,
    split_track_layout,
)
from acautotune.paths import AcPaths, discover

PERSONAL_BEST_TEXT = """\
[BMW_M3_GT2@KS_MONZA66-JUNIOR]
DATE=1791704488000
TIME=48606

[CADILLAC_CT5V_BLACKWING_C@MIAMI_F1-LAYOUT_F1_2026]
DATE=1792847128602
TIME=118025

[KS_MAZDA_MIATA@ST_MAYONGTK]
DATE=1791544376000
TIME=70806

[NO_LAPS_YET@SOME_TRACK]
"""

RACE_INI = (
    "[RACE]\r\n"
    "TRACK=sx_lemans\r\n"
    "CONFIG_TRACK=24h_2026\r\n"
    "MODEL=cadillac_ct5v_blackwing_c\r\n"
    "AI_LEVEL=98\r\n"
    "\r\n"
    "[TEMPERATURE]\r\n"
    "AMBIENT=26\r\n"
    "ROAD=37\r\n"
    "\r\n"
    "[WEATHER]\r\n"
    "NAME=3_clear\r\n"
)


def session_document() -> dict:
    """A session record shaped like the ones the game writes."""
    return {
        "track": "sx_lemans-24h_2026",
        "number_of_sessions": 1,
        "players": [
            {"name": "Hanson", "car": "cadillac_ct5v_blackwing_c", "skin": "14"},
            {"name": "GTR1994", "car": "cadillac_ct5v_blackwing_c", "skin": "6"},
        ],
        "sessions": [
            {
                "event": 0,
                "name": "Practice",
                "type": 1,
                "lapsCount": 0,
                "duration": 50,
                "laps": [
                    {
                        "lap": 0,
                        "car": 0,
                        "sectors": [404713, 99270, 54086],
                        "time": -1,
                        "cuts": 1,
                        "tyre": "S",
                    },
                    {
                        "lap": 1,
                        "car": 0,
                        "sectors": [103103, 94104, 52912],
                        "time": 250119,
                        "cuts": 0,
                        "tyre": "S",
                    },
                    {
                        "lap": 2,
                        "car": 1,
                        "sectors": [97953, 89959, 48677],
                        "time": 236340,
                        "cuts": 0,
                        "tyre": "S",
                    },
                ],
                "lapstotal": [2, 1],
                "bestLaps": [
                    {"car": 0, "time": 250119, "lap": 1},
                    {"car": 1, "time": 236340, "lap": 2},
                ],
            }
        ],
        "extras": [{"name": "bestlap", "time": 247391}],
        "__raceIni": RACE_INI,
    }


@pytest.fixture
def personal_best_file(tmp_path: Path) -> Path:
    path = tmp_path / "personalbest.ini"
    path.write_text(PERSONAL_BEST_TEXT, encoding="utf-8")
    return path


@pytest.fixture
def session_file(tmp_path: Path) -> Path:
    path = tmp_path / "260913-205403.json"
    path.write_text(json.dumps(session_document()), encoding="utf-8")
    return path


# --- personal bests -------------------------------------------------------


def test_reads_the_personal_bests_of_a_file(personal_best_file: Path) -> None:
    bests = read_personal_bests(personal_best_file)
    assert len(bests) == 3

    monza = bests[0]
    assert monza.car_id == "BMW_M3_GT2"
    assert monza.track_id == "ks_monza66"
    assert monza.layout_id == "junior"
    assert monza.lap_time_ms == 48606
    assert monza.date_ms == 1791704488000


def test_sorts_the_personal_bests_by_car_and_then_track(personal_best_file: Path) -> None:
    bests = read_personal_bests(personal_best_file)
    assert [(best.car_id, best.track_id) for best in bests] == [
        ("BMW_M3_GT2", "ks_monza66"),
        ("CADILLAC_CT5V_BLACKWING_C", "miami_f1"),
        ("KS_MAZDA_MIATA", "st_mayongtk"),
    ]


def test_skips_a_section_without_any_values(personal_best_file: Path) -> None:
    bests = read_personal_bests(personal_best_file)
    assert all(best.car_id != "NO_LAPS_YET" for best in bests)


def test_splits_a_track_from_its_layout() -> None:
    assert split_track_layout("MIAMI_F1-LAYOUT_F1_2026") == ("miami_f1", "layout_f1_2026")
    assert split_track_layout("ST_MAYONGTK") == ("st_mayongtk", "")
    assert split_track_layout("KS_MONZA66-JUNIOR") == ("ks_monza66", "junior")


def test_keeps_the_casing_the_file_used_for_the_car(personal_best_file: Path) -> None:
    bests = read_personal_bests(personal_best_file)
    assert bests[0].car_id == "BMW_M3_GT2"


# --- session records ------------------------------------------------------


def test_reads_a_session_record(session_file: Path) -> None:
    record = read_session(session_file)

    assert record.path == session_file
    assert record.track_id == "sx_lemans"
    assert record.layout_id == "24h_2026"
    assert record.players == (
        ("Hanson", "cadillac_ct5v_blackwing_c"),
        ("GTR1994", "cadillac_ct5v_blackwing_c"),
    )
    assert record.car_id == "cadillac_ct5v_blackwing_c"
    assert record.ai_level == 98


def test_reads_the_conditions_of_the_session(session_file: Path) -> None:
    record = read_session(session_file)

    assert len(record.sessions) == 1
    session = record.sessions[0]
    assert session.name == "Practice"
    assert session.event == 0
    assert session.session_type == 1
    assert session.duration_minutes == 50
    assert session.ambient_c == pytest.approx(26.0)
    assert session.road_c == pytest.approx(37.0)
    assert session.weather == "3_clear"
    assert session.track_id == "sx_lemans"
    assert session.layout_id == "24h_2026"


def test_reports_an_invalid_lap_as_invalid(session_file: Path) -> None:
    record = read_session(session_file)

    first = record.laps[0]
    assert first.time_ms == -1
    assert not first.is_valid
    assert first.cuts == 1
    assert first.sectors_ms == (404713, 99270, 54086)

    second = record.laps[1]
    assert second.time_ms == 250119
    assert second.is_valid


def test_reads_the_best_lap_of_every_car(session_file: Path) -> None:
    record = read_session(session_file)
    assert record.best_laps == {0: 250119, 1: 236340}


def test_finds_the_laps_of_one_driver(session_file: Path) -> None:
    record = read_session(session_file)

    laps = driver_laps(record, "Hanson")
    assert len(laps) == 2
    assert all(lap.car_index == 0 for lap in laps)

    assert len(driver_laps(record, "GTR1994")) == 1
    assert driver_laps(record, "Nobody") == ()


def test_lists_the_session_files_in_order(tmp_path: Path) -> None:
    sessions = tmp_path / "Progress" / "Sessions"
    sessions.mkdir(parents=True)
    for name in ("260913-205403.json", "260906-205447.json", "notes.txt"):
        (sessions / name).write_text("{}", encoding="utf-8")

    found = list_sessions(tmp_path / "Progress")
    assert [path.name for path in found] == ["260906-205447.json", "260913-205403.json"]


# --- pace -----------------------------------------------------------------


def test_pace_variability_is_zero_for_a_constant_pace() -> None:
    assert pace_variability([100_000, 100_000, 100_000]) == 0.0


def test_pace_variability_grows_with_a_varying_pace() -> None:
    assert pace_variability([100_000, 110_000, 90_000]) > 0.0
    assert pace_variability([100_000, 110_000, 90_000]) > pace_variability(
        [100_000, 101_000, 99_000]
    )


def test_pace_variability_needs_two_laps() -> None:
    assert pace_variability([]) == 0.0
    assert pace_variability([100_000]) == 0.0


def test_pace_variability_ignores_invalid_laps() -> None:
    assert pace_variability([100_000, -1, 100_000]) == 0.0
    assert pace_variability([100_000, -1, 110_000]) > 0.0


# --- against the real installation -----------------------------------------


def ac_paths() -> AcPaths:
    """The real locations, or a skip when the game is not installed here."""
    try:
        return discover()
    except Exception as error:
        pytest.skip(f"Assetto Corsa is not installed here: {error}")


@pytest.mark.slow
def test_reads_the_real_personal_bests() -> None:
    paths = ac_paths()

    bests = read_personal_bests(paths.personal_best_file)
    assert len(bests) >= 5

    monza = [
        best for best in bests if best.car_id == "BMW_M3_GT2" and best.track_id == "ks_monza66"
    ]
    assert monza, "the M3 GT2 has no personal best at Monza"
    assert monza[0].layout_id == "junior"
    assert monza[0].lap_time_ms == 48606


@pytest.mark.slow
def test_reads_every_real_session_record() -> None:
    paths = ac_paths()

    files = list_sessions(paths.progress_root)
    assert files, "the game wrote no session records"

    records = [read_session(path) for path in files]
    assert all(record.track_id for record in records)
    assert all(record.players for record in records)
    assert any(driver_laps(record, "Hanson") for record in records)
