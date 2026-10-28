"""Tests for the assistant: reading what the driver said, and saying it back.

The model itself is not stubbed. What is tested here is the part of the
assistant that belongs to this program: the complaint is checked against
the rule book's own vocabulary, and the facts the model is given are the
facts the tool measured.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from acautotune.assistant.answer import Facts
from acautotune.assistant.client import LlmError, LlmSettings, ask_any, clean_text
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
    assert not heard.asks_for_something_open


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

    assert heard.asks_for_something_open
    assert heard.question == "Is it the slow corners or the fast ones?"


def test_a_question_about_a_field_the_driver_stated_is_not_asked() -> None:
    """A model asked for the one thing that would change its answer always
    finds something, even when it has been told the phase, the speed and that
    the symptom repeats. A complaint that stated them is answerable now, and
    interrogating the driver about it wastes his time."""
    answer = json.dumps(
        {
            "symptom_class": "understeer",
            "phase": "entry",
            "speed_regime": "low",
            "context": ["entry", "low speed", "every lap"],
            "question": "Does the understeer occur at turn-in or after steering is held?",
        }
    )

    heard = read_complaint(answer)

    assert not heard.asks_for_something_open
    assert heard.question
    assert heard.complaint.phase == "entry"
    assert heard.complaint.speed_regime == "low"


def test_one_open_field_is_enough_to_ask() -> None:
    """The phase stated and the speed open is still one thing worth asking."""
    answer = json.dumps(
        {
            "symptom_class": "understeer",
            "phase": "entry",
            "speed_regime": "any",
            "question": "Slow corners or fast ones?",
        }
    )

    assert read_complaint(answer).asks_for_something_open


def test_the_facts_are_the_numbers_the_tool_measured() -> None:
    facts = Facts(
        lines=("The car is a bmw_z4_gt3.", "understeer_ratio = 1.1369"),
        numbers={"understeer_ratio": 1.1369},
    )

    assert "understeer_ratio = 1.1369" in facts.text()
    assert facts.numbers["understeer_ratio"] == 1.1369


def test_a_number_the_measurements_do_not_carry_is_named() -> None:
    """The model is told that a number which is not among the facts is one it
    made up, and the ones it did make up are given back."""
    from acautotune.assistant.answer import invented_numbers

    facts = Facts(
        lines=("The car is a bmw_z4_gt3.", "understeer_ratio = 1.1369"),
        numbers={"understeer_ratio": 1.1369},
    )

    made_up = invented_numbers(
        "The front is loose, the ratio is 1.1369 and the grip is 1.8.", facts
    )

    assert made_up == (1.8,)


def test_a_number_the_measurements_carry_is_not_named() -> None:
    from acautotune.assistant.answer import invented_numbers

    facts = Facts(
        lines=("The car is a bmw_z4_gt3.", "understeer_ratio = 1.1369"),
        numbers={"understeer_ratio": 1.1369},
    )

    assert invented_numbers("The ratio is 1.1369 and the car is a bmw_z4_gt3.", facts) == ()


def test_a_number_quoted_rounded_is_the_same_number() -> None:
    from acautotune.assistant.answer import invented_numbers

    facts = Facts(
        lines=("understeer_ratio = 1.1369",),
        numbers={"understeer_ratio": 1.1369},
    )

    assert invented_numbers("The ratio is 1.14.", facts) == ()


def test_a_number_the_facts_carry_in_their_text_is_allowed() -> None:
    """The values of the adjustments and the lap times are in the facts' text,
    and the driver is entitled to hear them again."""
    from acautotune.assistant.answer import invented_numbers

    facts = Facts(
        lines=("ARB_FRONT 4 -> 1", "the best lap was 72.015 s"),
        numbers={},
    )

    assert invented_numbers("Take the front bar from 4 to 1; the lap was 72.0 s.", facts) == ()


def test_the_numbers_in_a_piece_of_text_are_read() -> None:
    from acautotune.assistant.answer import numbers_in

    assert numbers_in("the front is 1.1369 and the rear -0.25") == (1.1369, -0.25)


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


def test_the_providers_of_the_machine_are_named_with_their_state(tmp_path: Path) -> None:
    """A machine that cannot reach a model says which of its providers is the
    reason."""
    config = tmp_path / "config.yaml"
    config.write_text(
        "provider:\n"
        "  real:\n"
        "    options:\n"
        f"      apiKey: {'k' * 40}\n"
        "      baseURL: https://real.test/v1\n"
        "    models:\n"
        "      - id: real-model\n"
        "  placeholder:\n"
        "    options:\n"
        "      apiKey: sk-xxx\n"
        "      baseURL: https://placeholder.test/v1\n"
        "    models:\n"
        "      - id: placeholder-model\n",
        encoding="utf-8",
    )

    found = LlmSettings.providers(config)

    assert found == [
        ("real", "https://real.test/v1", True),
        ("placeholder", "https://placeholder.test/v1", False),
    ]


def test_a_machine_with_no_configuration_has_no_providers(tmp_path: Path) -> None:
    assert LlmSettings.providers(tmp_path / "nothing.yaml") == []


def test_every_provider_with_a_usable_key_is_a_candidate(tmp_path: Path) -> None:
    """A machine may have several providers, and one of them may be refused."""
    config = tmp_path / "config.yaml"
    config.write_text(
        "provider:\n"
        "  first:\n"
        "    options:\n"
        f"      apiKey: {'k' * 40}\n"
        "      baseURL: https://first.test/v1\n"
        "    models:\n"
        "      - id: first-model\n"
        "  second:\n"
        "    options:\n"
        f"      apiKey: {'k' * 40}\n"
        "      baseURL: https://second.test/v1\n"
        "    models:\n"
        "      - id: second-model\n"
        "  third:\n"
        "    options:\n"
        "      apiKey: sk-xxx\n"
        "      baseURL: https://third.test/v1\n"
        "    models:\n"
        "      - id: third-model\n",
        encoding="utf-8",
    )

    found = LlmSettings.candidates(config)

    assert [settings.model for settings in found] == ["first-model", "second-model"]


def test_the_first_answer_is_the_one_that_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    """The providers are asked in turn until one answers.

    The network is stood in for: a model is a service that cannot exist
    inside a test. What is under test is the order the providers are asked
    in and the fact that the first answer is the one taken.
    """
    asked: list[str] = []

    def fake_post(url, headers=None, json=None, timeout=None):
        asked.append(json["model"])
        if json["model"] == "second-model":
            return _Response({"content": [{"type": "text", "text": "the answer"}]})
        raise _Refused("refused")

    monkeypatch.setattr("acautotune.assistant.client.httpx.post", fake_post)

    text, settings = ask_any(
        [
            LlmSettings(base_url="https://first.test/v1", api_key="k" * 40, model="first-model"),
            LlmSettings(base_url="https://second.test/v1", api_key="k" * 40, model="second-model"),
        ],
        "system",
        "prompt",
    )

    assert asked == ["first-model", "second-model"]
    assert text == "the answer"
    assert settings.model == "second-model"


def test_a_machine_where_no_model_answers_says_why_each_one_did_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The network is stood in for; the reasons are the part under test."""

    def fake_post(url, headers=None, json=None, timeout=None):
        raise _Refused("refused")

    monkeypatch.setattr("acautotune.assistant.client.httpx.post", fake_post)

    with pytest.raises(LlmError) as failure:
        ask_any(
            [
                LlmSettings(
                    base_url="https://first.test/v1", api_key="k" * 40, model="first-model"
                ),
                LlmSettings(
                    base_url="https://second.test/v1", api_key="k" * 40, model="second-model"
                ),
            ],
            "system",
            "prompt",
        )

    message = str(failure.value)
    assert "first-model" in message
    assert "second-model" in message
    assert "refused" in message


def test_no_candidate_at_all_is_refused() -> None:
    with pytest.raises(LlmError, match="no model is configured"):
        ask_any([], "system", "prompt")


class _Refused(httpx.HTTPError):
    """A provider that refused the call.

    The network is stood in for here: a model is a service that cannot exist
    inside a test. What is under test is the order the providers are asked
    in, the fact that the first answer is the one taken, and the reasons a
    machine with no working provider gives.
    """


class _Response:
    """A reply from a provider."""

    def __init__(self, document: dict) -> None:
        self._document = document

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._document

