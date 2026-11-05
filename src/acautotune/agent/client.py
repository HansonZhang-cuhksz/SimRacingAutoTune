from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..assistant.client import LlmError

# The NVIDIA client.
#
# The owner's key comes from the environment, and the endpoint is the
# OpenAI-compatible chat API NVIDIA runs for the models on build.nvidia.com.
# Four models are asked in the order the owner named them -- step5, then
# deepseek-v4.1-flash, then glm5.3-flash, then minimax-m3.1-flash -- and the
# names the endpoint itself uses for those four are what the chain holds,
# verified against the endpoint's own model list on 2026-11-01.
#
# Only a timeout moves the chain on: a model that is slow is one thing, and
# the next model may answer, but a refusal or a server error is a fact about
# the request or the key, and asking another model the same broken request
# hides it. When every model in the chain has timed out, the call raises and
# the run stops, which is what "pause and raise error" means here.

#: The environment variable holding the NVIDIA key.
ENV_API_KEY = "NVIDIA_API_KEY"
#: The environment variable that overrides the model chain, comma separated.
ENV_MODELS = "ACAUTOTUNE_NVIDIA_MODELS"
#: The environment variable that overrides how long one model may take.
ENV_TIMEOUT_S = "ACAUTOTUNE_NVIDIA_TIMEOUT_S"
#: The environment variable that overrides the liveness probe's budget.
ENV_PROBE_TIMEOUT_S = "ACAUTOTUNE_NVIDIA_PROBE_TIMEOUT_S"
#: The NVIDIA endpoint, OpenAI-compatible.
BASE_URL = "https://integrate.api.nvidia.com/v1"
#: How long one model may take before the chain moves on, in seconds.
#:
#: Measured on this machine on 2026-11-01: the chain's models answered a
#: three-word question in 2 s, 16 s, 58 s and 86 s, and a real agent turn --
#: the system prompt, the tool schemas and a stint's measurements -- in 295 s.
#: The budget has to clear the real turn, not the short one.
TIMEOUT_S = 600.0
#: How long the liveness probe may take, in seconds.
#:
#: One of the chain's models is slow and variable: measured on this machine
#: on 2026-11-01, it hung for five minutes on one call and answered in
#: twenty-two seconds on the next. The probe asks each model a question too
#: small to think about, and the first that answers is the one the run uses;
#: a model that was slow is asked last rather than never.
PROBE_TIMEOUT_S = 90.0
#: The most tokens one answer may carry.
MAX_TOKENS = 4096

#: The statuses that mean the endpoint gave up on the model rather than
#: refusing the request.
GATEWAY_TIMEOUTS = (502, 503, 504)

#: The default model hosted on NVIDIA NIM.
DEFAULT_MODEL = "google/gemma-4-31b-it"

#: The default model chain: single model without a downgrade chain.
DEFAULT_CHAIN = (DEFAULT_MODEL,)


class EveryModelTimedOut(LlmError):
    """Every model in the chain timed out; the run stops."""


def key_from_the_machine() -> str:
    """The NVIDIA key, from wherever the machine keeps it.

    The key is normally set in the machine's own environment, which is where
    Windows puts what a person sets in the system's settings or with `setx`.
    A process that was already running when it was set does not inherit it,
    so the user's own environment block is read as well: otherwise the
    program would say the key is missing on the very machine that has it.
    """
    key = os.environ.get(ENV_API_KEY, "")
    if key:
        return key
    if os.name != "nt":
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as handle:
            value, _kind = winreg.QueryValueEx(handle, ENV_API_KEY)
    except OSError:
        return ""
    return str(value) if value else ""


@dataclass(frozen=True)
class ToolCall:
    """One tool the model asked for."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ChatReply:
    """What one call to the chain gave back.

    `message` is the assistant message the API returned, kept whole so the
    conversation can be continued exactly as the API shaped it.
    """

    model: str
    message: dict[str, Any]
    text: str
    tool_calls: tuple[ToolCall, ...] = field(default_factory=tuple)


def http_client(**kwargs: Any) -> httpx.Client:
    """An HTTP client that ignores a SOCKS ALL_PROXY when socksio is absent."""
    try:
        return httpx.Client(**kwargs)
    except ImportError:
        saved = {
            name: os.environ.pop(name)
            for name in ("ALL_PROXY", "all_proxy")
            if name in os.environ
        }
        try:
            return httpx.Client(**kwargs)
        finally:
            os.environ.update(saved)


class NvidiaClient:
    """The chain of NVIDIA models, asked in order until one answers.

    `transport` is where a test stands in for the network: everything else
    -- the chain order, the downgrade on timeout only, the refusal to move
    on from any other failure, the shape of what is sent -- is the real
    client.

    Two things this machine taught it. One of the chain's models is listed by
    the endpoint and then hangs, so the chain probes for a model that
    answers before the real question is asked, and a model that hung is not
    asked again for the rest of the run. And the models are reasoning
    models: they spend their tokens thinking, so the budget for a real turn
    is several times what a short answer takes.
    """

    def __init__(
        self,
        api_key: str | None = None,
        chain: tuple[str, ...] = DEFAULT_CHAIN,
        timeout_s: float | None = None,
        probe_timeout_s: float | None = None,
        max_tokens: int = MAX_TOKENS,
        temperature: float | None = None,
        stream: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._chain = tuple(chain)
        if not self._chain:
            raise LlmError("the model chain is empty")
        self._timeout_s = timeout_s if timeout_s is not None else _number_from_env(
            ENV_TIMEOUT_S, TIMEOUT_S
        )
        self._probe_timeout_s = (
            probe_timeout_s
            if probe_timeout_s is not None
            else _number_from_env(ENV_PROBE_TIMEOUT_S, PROBE_TIMEOUT_S)
        )
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._stream = stream
        #: The models that did not answer, in the order they were found.
        self._slow: list[str] = []
        #: The model the probe found, which is asked first from then on.
        self._chosen: str | None = None
        self._client = http_client(
            base_url=BASE_URL,
            timeout=self._timeout_s,
            transport=transport,
        )

    @property
    def chain(self) -> tuple[str, ...]:
        """The models in the order they are asked."""
        return self._chain

    @property
    def slow(self) -> tuple[str, ...]:
        """The models that did not answer, in the order they were found."""
        return tuple(self._slow)

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        on_chunk: Callable[[str], None] | None = None,
    ) -> ChatReply:
        """One conversation turn, walking the chain until a model answers."""
        key = self._api_key if self._api_key is not None else key_from_the_machine()
        if not key:
            raise LlmError(f"no NVIDIA key: set {ENV_API_KEY}")
        body: dict[str, Any] = {
            "messages": list(messages),
            "max_tokens": self._max_tokens,
        }
        if self._temperature is not None:
            body["temperature"] = self._temperature
        if tools:
            body["tools"] = list(tools)
            body["tool_choice"] = "auto"

        if self._chosen is None:
            if len(self._chain) > 1:
                self._choose_a_model(key)
            else:
                self._chosen = self._chain[0]

        for model in self._order():
            body["model"] = model
            try:
                data = self._post(body, key, on_chunk=on_chunk)
            except httpx.TimeoutException:
                if model not in self._slow:
                    self._slow.append(model)
                continue
            reply = _reply_of(data, model)
            if not reply.tool_calls and not reply.text.strip():
                # The model answered with nothing at all: measured on this
                # machine on 2026-11-01, one of the chain's models spent its
                # whole token budget thinking and returned neither words nor a
                # tool call. That is not an answer, and the next model in the
                # chain is asked.
                if model not in self._slow:
                    self._slow.append(model)
                continue
            if self._chosen is None:
                self._chosen = model
            return reply
        raise EveryModelTimedOut(
            "no model in the chain answered within "
            f"{self._timeout_s:.0f} seconds each: "
            f"{', '.join(self._slow) if self._slow else 'none of them'}. "
            "The run is stopped; check the network or the NVIDIA endpoint and run it again."
        )

    def _order(self) -> tuple[str, ...]:
        """The chain in the order it is asked: the model that answered first,
        then the rest of the owner's order, and the models that were slow
        last.

        A model that did not answer is not dropped: measured on this machine
        on 2026-11-01, the first model in the chain hung for five minutes on
        one call and answered in twenty-two seconds on the next. So a model
        that was slow is asked last, not never.
        """
        slow = set(self._slow)
        first = [model for model in self._chain if model == self._chosen]
        alive = [
            model
            for model in self._chain
            if model not in slow and model not in first
        ]
        return tuple(first + alive + [model for model in self._chain if model in slow])

    def _choose_a_model(self, key: str) -> None:
        """Find the model that answers, before the real question is asked.

        The endpoint lists a model that sometimes hangs. Asked the real
        question, it can take the whole budget of the turn; asked the
        smallest question there is, it is found out in a fraction of it, once.
        The model that answers the probe is the one the run uses.

        The probe is an optimisation and not a gate: when no model answers it,
        the run carries on and asks them all with the full budget, because a
        model that was slow is slow and not broken.
        """
        probe = {
            "messages": [{"role": "user", "content": "Reply with the word ok."}],
            "max_tokens": 16,
        }
        for model in self._chain:
            if model in self._slow:
                continue
            probe["model"] = model
            try:
                self._post(probe, key, timeout=self._probe_timeout_s)
            except httpx.TimeoutException:
                self._slow.append(model)
                continue
            self._chosen = model
            return

    def _post(
        self,
        body: dict[str, Any],
        key: str,
        timeout: float | None = None,
        on_chunk: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """One POST, with failures stated rather than carried on from."""
        timeout_val = self._timeout_s if timeout is None else timeout
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        }
        if self._stream:
            body_stream = dict(body)
            body_stream["stream"] = True
            try:
                with self._client.stream(
                    "POST",
                    "/chat/completions",
                    headers=headers,
                    json=body_stream,
                    timeout=timeout_val,
                ) as response:
                    return self._handle_stream_response(response, on_chunk=on_chunk)
            except httpx.TimeoutException:
                raise
            except httpx.HTTPError as error:
                raise LlmError(f"the NVIDIA endpoint could not be reached: {error}") from error

        try:
            response = self._client.post(
                "/chat/completions",
                headers=headers,
                json=body,
                timeout=timeout_val,
            )
        except httpx.TimeoutException:
            raise
        except httpx.HTTPError as error:
            raise LlmError(f"the NVIDIA endpoint could not be reached: {error}") from error
        return self._handle_json_response(response, on_chunk=on_chunk)

    def _handle_json_response(
        self, response: httpx.Response, on_chunk: Callable[[str], None] | None = None
    ) -> dict[str, Any]:
        if response.status_code >= 400:
            if response.status_code in GATEWAY_TIMEOUTS:
                raise httpx.ReadTimeout(
                    f"the endpoint answered {response.status_code} for this model"
                )
            raise LlmError(
                f"the NVIDIA endpoint answered {response.status_code}: "
                f"{response.text[:300]}"
            )
        try:
            data = response.json()
        except ValueError as error:
            raise LlmError(f"the endpoint's answer was not JSON: {error}") from error
        if not isinstance(data, dict):
            raise LlmError("the endpoint's answer was not an object")
        if on_chunk is not None:
            choices = data.get("choices")
            if isinstance(choices, list) and choices:
                first = choices[0]
                if isinstance(first, dict):
                    msg = first.get("message")
                    if isinstance(msg, dict) and msg.get("content"):
                        on_chunk(str(msg["content"]))
        return data

    def _handle_stream_response(
        self, response: httpx.Response, on_chunk: Callable[[str], None] | None = None
    ) -> dict[str, Any]:
        if response.status_code >= 400:
            if response.status_code in GATEWAY_TIMEOUTS:
                raise httpx.ReadTimeout(
                    f"the endpoint answered {response.status_code} for this model"
                )
            body_text = response.read().decode("utf-8", errors="replace")
            raise LlmError(
                f"the NVIDIA endpoint answered {response.status_code}: {body_text[:300]}"
            )

        content_type = response.headers.get("content-type", "")
        if "text/event-stream" not in content_type:
            return self._handle_json_response(response, on_chunk=on_chunk)

        text_chunks: list[str] = []
        tool_calls_map: dict[int, dict[str, Any]] = {}
        for line in response.iter_lines():
            if not line or not line.startswith("data: "):
                continue
            data_str = line[len("data: "):].strip()
            if data_str == "[DONE]":
                break
            try:
                chunk = json.loads(data_str)
            except Exception:
                continue
            choices = chunk.get("choices")
            if not isinstance(choices, list) or not choices:
                continue
            delta = choices[0].get("delta", {})
            if not isinstance(delta, dict):
                continue
            content = delta.get("content")
            if content:
                text_chunks.append(content)
                if on_chunk is not None:
                    on_chunk(content)
            for tc in delta.get("tool_calls") or ():
                if not isinstance(tc, dict):
                    continue
                idx = tc.get("index", 0)
                if idx not in tool_calls_map:
                    tool_calls_map[idx] = {
                        "id": tc.get("id") or f"call_{idx}",
                        "type": "function",
                        "function": {
                            "name": tc.get("function", {}).get("name") or "",
                            "arguments": "",
                        },
                    }
                fn = tc.get("function", {})
                if isinstance(fn, dict):
                    if fn.get("name") and not tool_calls_map[idx]["function"]["name"]:
                        tool_calls_map[idx]["function"]["name"] = fn["name"]
                    if fn.get("arguments"):
                        tool_calls_map[idx]["function"]["arguments"] += fn["arguments"]

        message: dict[str, Any] = {
            "role": "assistant",
            "content": "".join(text_chunks) if text_chunks else None,
        }
        if tool_calls_map:
            message["tool_calls"] = [tool_calls_map[i] for i in sorted(tool_calls_map.keys())]

        return {"choices": [{"message": message}]}


def _reply_of(data: dict[str, Any], model: str) -> ChatReply:
    """The reply, from one endpoint answer."""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LlmError(f"{model} answered with no choices")
    first = choices[0]
    if not isinstance(first, dict):
        raise LlmError(f"{model}'s answer was not readable")
    message = first.get("message")
    if not isinstance(message, dict):
        raise LlmError(f"{model}'s answer carried no message")
    content = message.get("content")
    text = content if isinstance(content, str) else ""
    calls: list[ToolCall] = []
    for raw in message.get("tool_calls") or ():
        if not isinstance(raw, dict):
            raise LlmError(f"{model} asked for a tool call that was not readable")
        call_id = raw.get("id")
        function = raw.get("function")
        if not isinstance(call_id, str) or not isinstance(function, dict):
            raise LlmError(f"{model} asked for a tool call that was not readable")
        name = function.get("name")
        if not isinstance(name, str):
            raise LlmError(f"{model} asked for a tool call with no name")
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except (TypeError, ValueError) as error:
            raise LlmError(
                f"{model} asked for {name} with arguments that were not JSON: {error}"
            ) from error
        if not isinstance(arguments, dict):
            raise LlmError(f"{model} asked for {name} with arguments that were not an object")
        calls.append(ToolCall(id=call_id, name=name, arguments=arguments))
    return ChatReply(model=model, message=message, text=text, tool_calls=tuple(calls))


def chain_from_environment(default: tuple[str, ...] = DEFAULT_CHAIN) -> tuple[str, ...]:
    """The chain, or the owner's override of it when one is set."""
    raw = os.environ.get(ENV_MODELS)
    if not raw:
        return default
    names = tuple(part.strip() for part in raw.split(",") if part.strip())
    return names or default


def _number_from_env(name: str, default: float) -> float:
    """A number from the environment, or the default when it is not there."""
    raw = os.environ.get(name, "")
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default
