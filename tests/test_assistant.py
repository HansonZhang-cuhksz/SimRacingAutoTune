"""Tests for the assistant: reading what the driver said, and saying it back.

The model itself is not stubbed. What is tested here is the part of the
assistant that belongs to this program: the complaint is checked against
the rule book's own vocabulary, and the facts the model is given are the
facts the tool measured.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from acautotune.assistant.answer import Facts
from acautotune.assistant.client import LlmError, LlmSettings, clean_text
from acautotune.assistant.intake import IntakeError, read_complaint


def test_a_line_is_read_without_the_marks_a_shell_adds() -> None:
    """A byte order mark is a fact about the delivery, not about what was said."""
    assert clean_text("﻿﻿apply") == "apply"
    assert clean_text("  the car pushes  ") == "the car pushes"


def test_a_complaint_is_read_from_the_model_s_answer() -> None:
    answer = json.dumps(
        {
            "symptom_class": "understeer",
            "phase": "entry",
            "speed_regime": "any",
            "context": ["pushes on turn-in"],
            "question": "",
        }
    )

    heard = read_complaint(answer)

    assert heard.complaint.symptom_class == "understeer"
    assert heard.complaint.phase == "entry"
    assert heard.complaint.context == ("pushes on turn-in",)
    assert heard.complete


def test_an_answer_wrapped_in_words_is_still_read() -> None:
    """The model often writes a sentence around the object."""
    answer = (
        "Here is what I heard:\n"
        '{"symptom_class": "understeer", "phase": "mid_corner", '
        '"speed_regime": "low", "context": [], "question": ""}\n'
        "Anything else?"
    )

    heard = read_complaint(answer)

    assert heard.complaint.phase == "mid_corner"
    assert heard.complaint.speed_regime == "low"


def test_a_symptom_no_rule_covers_is_refused() -> None:
    """The model cannot invent a symptom the rule book does not have."""
    answer = json.dumps({"symptom_class": "wobbling", "phase": "any"})

    with pytest.raises(IntakeError, match="no rule covers"):
        read_complaint(answer)


def test_a_phase_no_rule_covers_is_refused() -> None:
    answer = json.dumps({"symptom_class": "understeer", "phase": "whenever"})

    with pytest.raises(IntakeError, match="phase"):
        read_complaint(answer)


def test_an_answer_that_is_not_an_object_is_refused() -> None:
    with pytest.raises(IntakeError):
        read_complaint("I could not tell what the driver meant.")


def test_a_missing_thing_the_driver_has_to_say_is_asked_for() -> None:
    answer = json.dumps(
        {
            "symptom_class": "understeer",
            "phase": "any",
            "speed_regime": "any",
            "question": "Is it the slow corners or the fast ones?",
        }
    )

    heard = read_complaint(answer)

    assert not heard.complete
    assert heard.question == "Is it the slow corners or the fast ones?"


def test_the_facts_are_the_numbers_the_tool_measured() -> None:
    facts = Facts(
        lines=("The car is a bmw_z4_gt3.", "understeer_ratio = 1.1369"),
        numbers={"understeer_ratio": 1.1369},
    )

    assert "understeer_ratio = 1.1369" in facts.text()
    assert facts.numbers["understeer_ratio"] == 1.1369


def test_the_settings_come_from_the_environment(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ACAUTOTUNE_LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("ACAUTOTUNE_LLM_API_KEY", "k" * 40)
    monkeypatch.setenv("ACAUTOTUNE_LLM_MODEL", "some-model")

    settings = LlmSettings.resolve()

    assert settings is not None
    assert settings.base_url == "https://example.test/v1"
    assert settings.model == "some-model"


def test_a_provider_with_a_placeholder_key_is_not_used(tmp_path: Path) -> None:
    """A provider whose key is a placeholder cannot answer."""
    config = tmp_path / "config.yaml"
    config.write_text(
        "provider:\n"
        "  minimax:\n"
        "    options:\n"
        "      apiKey: sk-xxx\n"
        "      baseURL: https://example.test/v1\n"
        "    models:\n"
        "      - id: some-model\n",
        encoding="utf-8",
    )

    assert LlmSettings.from_config(config) is None


def test_a_provider_with_a_real_key_is_used(tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(
        "provider:\n"
        "  somewhere:\n"
        "    options:\n"
        f"      apiKey: {'k' * 40}\n"
        "      baseURL: https://example.test/v1\n"
        "    models:\n"
        "      - id: some-model\n",
        encoding="utf-8",
    )

    settings = LlmSettings.from_config(config)

    assert settings is not None
    assert settings.model == "some-model"
    assert settings.base_url == "https://example.test/v1"


def test_no_model_at_all_is_reported_plainly(tmp_path: Path) -> None:
    with pytest.raises(LlmError, match="no model is configured"):
        LlmSettings.resolve(tmp_path / "nothing.yaml")
