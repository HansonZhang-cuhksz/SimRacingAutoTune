from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import httpx
import yaml

# Where the model lives.
#
# The assistant needs a model to do the two things only a model can do:
# read what the driver said, and say it back in the driver's language. It
# does not need one to decide anything: the numbers come from the tool.
#
# The settings come from the environment when they are set there, and
# otherwise from the machine's own provider configuration, so the program
# uses the provider the machine is already set up for.

#: The environment variable holding the model's base URL.
ENV_BASE_URL = "ACAUTOTUNE_LLM_BASE_URL"
#: The environment variable holding the model's key.
ENV_API_KEY = "ACAUTOTUNE_LLM_API_KEY"
#: The environment variable holding the model's name.
ENV_MODEL = "ACAUTOTUNE_LLM_MODEL"
#: The environment variable holding the protocol: anthropic or openai.
ENV_PROTOCOL = "ACAUTOTUNE_LLM_PROTOCOL"

#: Where the machine keeps its provider configuration.
DEFAULT_CONFIG = Path.home() / ".minimax" / "config.yaml"

#: The Anthropic protocol's version header.
ANTHROPIC_VERSION = "2023-06-01"

#: How long a call may take, in seconds.
TIMEOUT_S = 120.0

#: The shortest a key may be and still be a key.
#:
#: A provider whose key is a placeholder is not a provider the program can
#: use, and pretending otherwise turns into a failed call with a message
#: about the wrong thing.
MIN_KEY_LENGTH = 20


class LlmError(RuntimeError):
    """Raised when the model cannot be reached or does not answer."""


def clean_text(text: str) -> str:
    """What was said, without the marks a shell may have added.

    A byte order mark at the start of a line is a fact about how the line
    was delivered, not about what was said, and it must not change what the
    driver is taken to have asked.
    """
    return text.replace("﻿", "").strip()


@dataclass(frozen=True)
class LlmSettings:
    """Where the model is and what it is called."""

    base_url: str
    api_key: str
    model: str
    protocol: str = "anthropic"
    max_tokens: int = 2048
    temperature: float | None = None

    @classmethod
    def from_environment(cls) -> LlmSettings | None:
        """The settings from the environment, when they are all there."""
        base_url = os.environ.get(ENV_BASE_URL)
        api_key = os.environ.get(ENV_API_KEY)
        model = os.environ.get(ENV_MODEL)
        if not (base_url and api_key and model):
            return None
        return cls(
            base_url=base_url,
            api_key=api_key,
            model=model,
            protocol=os.environ.get(ENV_PROTOCOL, "anthropic"),
        )

    @classmethod
    def from_config(cls, path: Path | None = None) -> LlmSettings | None:
        """The settings from the machine's provider configuration."""
        found = cls._from_config_file(path)
        return found[0] if found else None

    @classmethod
    def _from_config_file(cls, path: Path | None) -> list[LlmSettings]:
        """Every provider in the machine's configuration that has a usable key."""
        config_path = Path(path) if path else DEFAULT_CONFIG
        if not config_path.is_file():
            return []
        try:
            document = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as error:
            raise LlmError(f"cannot read the provider configuration at {config_path}: {error}") from error
        if not isinstance(document, dict):
            return []

        found: list[LlmSettings] = []
        seen: set[tuple[str, str, str]] = set()
        for providers in (document.get("custom_provider"), document.get("provider")):
            if not isinstance(providers, dict):
                continue
            for provider in providers.values():
                settings = cls._from_provider(provider)
                if settings is None:
                    continue
                key = (settings.base_url, settings.model, settings.protocol)
                if key in seen:
                    continue
                seen.add(key)
                found.append(settings)
        return found

    @classmethod
    def candidates(cls, path: Path | None = None) -> list[LlmSettings]:
        """Every model the machine is set up for, in the order they are set up.

        A machine may have several providers, and one of them may be refused
        or rate limited while another answers. The program asks each in turn
        and takes the first answer, so a machine with a working provider is
        not held up by one that is not working.
        """
        found: list[LlmSettings] = []
        from_env = cls.from_environment()
        if from_env is not None:
            found.append(from_env)
        found.extend(cls._from_config_file(path))
        return found

    @classmethod
    def _from_provider(cls, provider: object) -> LlmSettings | None:
        """The settings of one provider, when it has a usable key."""
        if not isinstance(provider, dict):
            return None
        options = provider.get("options")
        if not isinstance(options, dict):
            return None
        base_url = options.get("baseURL") or options.get("baseUrl")
        api_key = str(options.get("apiKey", ""))
        if not base_url or not api_key:
            return None
        if len(api_key) < MIN_KEY_LENGTH:
            # A placeholder rather than a credential.
            return None
        protocol = "anthropic"
        if (
            provider.get("npm") == "@ai-sdk/openai"
            or provider.get("api") == "openai-completions"
        ):
            protocol = "openai"
        model = _first_model(provider)
        if not model:
            return None
        return cls(
            base_url=str(base_url),
            api_key=api_key,
            model=model,
            protocol=protocol,
        )

    @classmethod
    def providers(cls, path: Path | None = None) -> list[tuple[str, str, bool]]:
        """Every provider the machine's configuration names.

        Each one is given with its address and whether its key is a
        credential or a placeholder, so that a machine that cannot reach a
        model can say which of them is the reason.
        """
        config_path = Path(path) if path else DEFAULT_CONFIG
        if not config_path.is_file():
            return []
        try:
            document = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            return []
        if not isinstance(document, dict):
            return []

        found: list[tuple[str, str, bool]] = []
        for providers in (document.get("custom_provider"), document.get("provider")):
            if not isinstance(providers, dict):
                continue
            for name, provider in providers.items():
                if not isinstance(provider, dict):
                    continue
                options = provider.get("options")
                if not isinstance(options, dict):
                    continue
                base_url = str(options.get("baseURL") or options.get("baseUrl") or "")
                key = str(options.get("apiKey", ""))
                found.append((str(name), base_url, len(key) >= MIN_KEY_LENGTH))
        return found

    @classmethod
    def resolve(cls, path: Path | None = None) -> LlmSettings:
        """The settings to use, from the environment or the machine's own."""
        found = cls.candidates(path)
        if found:
            return found[0]
        raise LlmError(
            f"no model is configured: set {ENV_BASE_URL}, {ENV_API_KEY} and {ENV_MODEL}, "
            f"or make sure {DEFAULT_CONFIG} names a provider"
        )


def _first_model(provider: dict) -> str | None:
    """The first model a provider lists."""
    models = provider.get("models")
    if isinstance(models, list) and models:
        first = models[0]
        if isinstance(first, dict):
            name = first.get("id") or first.get("name")
            return str(name) if name else None
        if isinstance(first, str):
            return first
    if isinstance(models, dict) and models:
        return str(next(iter(models)))
    return None


def ask(settings: LlmSettings, system: str, prompt: str) -> str:
    """One call to the model, and the answer as text."""
    if settings.protocol == "openai":
        url = f"{settings.base_url.rstrip('/')}/chat/completions"
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {settings.api_key}"}
        body: dict = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            body["messages"].insert(0, {"role": "system", "content": system})
        if settings.temperature is not None:
            body["temperature"] = settings.temperature
    else:
        url = f"{settings.base_url.rstrip('/')}/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": settings.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
        }
        body = {
            "model": settings.model,
            "max_tokens": settings.max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            body["system"] = system
        if settings.temperature is not None:
            body["temperature"] = settings.temperature

    try:
        response = httpx.post(url, headers=headers, json=body, timeout=TIMEOUT_S)
        response.raise_for_status()
        data = response.json()
    except httpx.HTTPError as error:
        raise LlmError(f"the model did not answer: {error}") from error
    except ValueError as error:
        raise LlmError(f"the model's answer was not readable: {error}") from error

    return _text_of(data)


def ask_any(
    candidates: list[LlmSettings], system: str, prompt: str
) -> tuple[str, LlmSettings]:
    """Ask each model in turn, and take the first answer.

    A machine may have several providers, and one of them may be refused or
    rate limited while another answers. Every failure is kept, so that a
    machine where none of them answers says why each one did not.
    """
    if not candidates:
        raise LlmError(
            f"no model is configured: set {ENV_BASE_URL}, {ENV_API_KEY} and {ENV_MODEL}, "
            f"or make sure {DEFAULT_CONFIG} names a provider"
        )
    problems: list[str] = []
    for settings in candidates:
        try:
            return ask(settings, system, prompt), settings
        except LlmError as error:
            problems.append(f"{settings.model} at {settings.base_url}: {error}")
    raise LlmError("no model answered: " + "; ".join(problems))


def _text_of(data: object) -> str:
    """The answer as plain text, whichever protocol produced it."""
    if not isinstance(data, dict):
        raise LlmError("the model's answer was not an object")
    if isinstance(data.get("content"), list):
        parts = []
        for block in data["content"]:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
        if parts:
            return "".join(parts)
    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str):
                    return content
    text = data.get("output_text")
    if isinstance(text, str):
        return text
    raise LlmError("the model's answer carried no text")
