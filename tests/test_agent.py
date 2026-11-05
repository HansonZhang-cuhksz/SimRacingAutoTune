"""The agentic layer: the model chain, the tool tunnel, the loop.

What is stood in for: the network (an httpx transport the tests hand in), the
game (a rig whose four calls answer from what the test gives it), and the
model (a scripted client that answers with set tool calls). What is real:
the chain's order and its refusal to move on from anything but a timeout,
the tunnel's validation of every value against the car's own declaration
and its one-change gate, the loop's stepping and its stop rule, and the
measurement of a stint from a recorded log, read and diagnosed by the real
code.

The recorded log and the game install are this machine's own, so the
stint-measuring tests skip when either is absent, the way the other tests
that use them do.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from acautotune.agent.client import (
    DEFAULT_CHAIN,
    ENV_MODELS,
    ChatReply,
    EveryModelTimedOut,
    NvidiaClient,
    ToolCall,
    chain_from_environment,
)
from acautotune.agent.loop import AgentError, Step, run
from acautotune.agent.tools import MIN_STINT_LAPS, Toolkit
from acautotune.assistant.client import LlmError
from acautotune.reference.session import DriveReport

ROOT = Path(__file__).resolve().parents[1]
AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
FULL_LOG = ROOT / "var" / "telemetry" / "ac-20261027-214411.csv"

HAS_Z4 = (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir()

#: A key long enough to look like a credential; the network is stood in for,
#: so the key only has to get past the emptiness check.
KEY = "nvapi-test-key-0123456789abcdef"


def _completion(text: str = "", tool_calls: list | None = None) -> dict:
    """One OpenAI-shaped answer, as the NVIDIA endpoint would frame it."""
    message = {"role": "assistant", "content": text}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"choices": [{"message": message}]}


# -- the chain -------------------------------------------------------------


def test_the_chain_names_the_models_the_endpoint_names() -> None:
    """The model the owner asked for, as the endpoint's list gives it.

    Pinned because a drift here is silent: a renamed model looks like a
    timeout to the user, and the program would fail to find the model.
    """
    assert DEFAULT_CHAIN == ("google/gemma-4-31b-it",)


def test_a_timeout_moves_the_chain_on() -> None:
    """The next model answers when the one before it is too slow."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body["model"])
        if len(seen) == 1:
            raise httpx.ReadTimeout("the model did not answer in time")
        return httpx.Response(200, json=_completion("hello from the second model"))

    client = NvidiaClient(api_key=KEY, chain=("slow-model", "quick-model"), transport=httpx.MockTransport(handler))
    reply = client.complete([{"role": "user", "content": "hi"}])

    # The probe asks the slow model, finds it will not answer, and asks the
    # quick one; the real question then goes to the quick one.
    assert seen == ["slow-model", "quick-model", "quick-model"]
    assert reply.model == "quick-model"
    assert reply.text == "hello from the second model"


def test_every_model_timing_out_stops_the_run_with_the_reason() -> None:
    """All four slow is a stopped run and a plain message, not a quiet slide."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("too slow")

    client = NvidiaClient(
        api_key=KEY,
        chain=("model-a", "model-b"),
        timeout_s=5.0,
        probe_timeout_s=5.0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(EveryModelTimedOut) as caught:
        client.complete([{"role": "user", "content": "hi"}])
    assert "model-a" in str(caught.value)
    assert "model-b" in str(caught.value)


def test_a_refusal_does_not_move_the_chain_on() -> None:
    """A server error is the request's own fault; another model gets the same one."""
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body["model"])
        return httpx.Response(500, text="internal")

    client = NvidiaClient(
        api_key=KEY,
        chain=("first", "second"),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(LlmError, match="500"):
        client.complete([{"role": "user", "content": "hi"}])
    assert seen == ["first"]


def test_no_key_is_stated_not_hidden(monkeypatch) -> None:
    """Without the key the call says what is missing.

    The key is looked for in the environment and in the machine's own
    settings, so the test has to take both away rather than assume the
    machine has neither.
    """
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.setattr("acautotune.agent.client.key_from_the_machine", lambda: "")
    client = NvidiaClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=_completion()))
    )
    with pytest.raises(LlmError, match="NVIDIA_API_KEY"):
        client.complete([{"role": "user", "content": "hi"}])


def test_the_key_is_read_from_the_machine_when_the_shell_has_none(monkeypatch) -> None:
    """A key set in the system's own settings is a key the program can use.

    The process that starts the program may have been running before the key
    was set, and Windows does not hand a running process what was set after
    it started. The machine's own environment block is read for that.
    """
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.setattr(
        "acautotune.agent.client.key_from_the_machine", lambda: "nvapi-from-the-machine"
    )
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization", ""))
        return httpx.Response(200, json=_completion("answered"))

    client = NvidiaClient(transport=httpx.MockTransport(handler))
    reply = client.complete([{"role": "user", "content": "hi"}])

    assert reply.text == "answered"
    # The real question carries the key.
    assert seen == ["Bearer nvapi-from-the-machine"]


def test_a_model_that_was_slow_is_asked_last_and_not_dropped() -> None:
    """A model that hung is slow, not broken.

    Measured on this machine: the first model in the chain hung for five
    minutes on one call and answered in twenty-two seconds on the next. So
    it is asked last, and it is still in the chain.
    """
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model = body["model"]
        asked.append(model)
        if model == "slow-model" and len(asked) < 3:
            raise httpx.ReadTimeout("the model did not answer in time")
        return httpx.Response(200, json=_completion("answered"))

    client = NvidiaClient(
        api_key=KEY,
        chain=("slow-model", "quick-model"),
        timeout_s=5.0,
        probe_timeout_s=5.0,
        transport=httpx.MockTransport(handler),
    )
    reply = client.complete([{"role": "user", "content": "hi"}])
    assert reply.model == "quick-model"
    assert client.slow == ("slow-model",)

    # The next turn asks the model that answers first, and the slow one is
    # not in the way.
    asked.clear()
    client.complete([{"role": "user", "content": "again"}])
    assert asked == ["quick-model"]


def test_a_probe_that_finds_nobody_is_not_the_end_of_the_run() -> None:
    """The probe is an optimisation; when it finds nothing the run carries on.

    A model that is slow now may answer later, so the run asks them all
    with the full budget rather than stopping.
    """
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model = body["model"]
        asked.append(model)
        if body["max_tokens"] == 16:
            # The probe: no answer.
            raise httpx.ReadTimeout("no answer")
        return httpx.Response(200, json=_completion("answered"))

    client = NvidiaClient(
        api_key=KEY,
        chain=("first-model", "second-model"),
        timeout_s=5.0,
        probe_timeout_s=5.0,
        transport=httpx.MockTransport(handler),
    )
    reply = client.complete([{"role": "user", "content": "hi"}])
    assert reply.text == "answered"
    assert reply.model == "first-model"


def test_a_gateway_timeout_moves_the_chain_on() -> None:
    """A 504 is a timeout wearing a status code.

    Measured on this machine: one of the chain's models answered 504 after
    302 seconds, which the endpoint's own gateway produced. The chain moves
    on for it, the way it does for a timeout.
    """
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model = body["model"]
        seen.append(model)
        if model == "gateway-model":
            return httpx.Response(504, text="gateway timeout")
        return httpx.Response(200, json=_completion("answered"))

    client = NvidiaClient(
        api_key=KEY,
        chain=("gateway-model", "quick-model"),
        timeout_s=5.0,
        probe_timeout_s=5.0,
        transport=httpx.MockTransport(handler),
    )
    reply = client.complete([{"role": "user", "content": "hi"}])
    assert reply.model == "quick-model"
    assert "gateway-model" in client.slow


def test_a_model_that_answers_with_nothing_is_not_an_answer() -> None:
    """One of the chain's models spends its whole budget thinking and says
    nothing: neither words nor a tool call. That is not an answer, and the
    next model in the chain is asked."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["model"] == "empty-model":
            return httpx.Response(200, json=_completion("", None))
        return httpx.Response(200, json=_completion("here is the change"))

    client = NvidiaClient(
        api_key=KEY,
        chain=("empty-model", "worded-model"),
        timeout_s=5.0,
        probe_timeout_s=5.0,
        transport=httpx.MockTransport(handler),
    )
    reply = client.complete([{"role": "user", "content": "hi"}])
    assert reply.model == "worded-model"
    assert reply.text == "here is the change"


def test_a_model_that_answers_the_probe_is_asked_first_from_then_on() -> None:
    """The probe does not reorder the owner's chain: the first that answers
    is the first that is asked, and the rest follow in the owner's order."""
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model = body["model"]
        asked.append(model)
        if model == "first-model" and len(body["messages"]) == 1:
            raise httpx.ReadTimeout("no answer")
        return httpx.Response(200, json=_completion("answered"))

    client = NvidiaClient(
        api_key=KEY,
        chain=("first-model", "second-model", "third-model"),
        timeout_s=5.0,
        probe_timeout_s=5.0,
        transport=httpx.MockTransport(handler),
    )
    client.complete([{"role": "user", "content": "hi"}])
    assert client._chosen == "second-model"
    assert asked[:3] == ["first-model", "second-model", "second-model"]


def test_no_model_answering_at_all_stops_the_run() -> None:
    """When not even the full budget gets an answer, the run stops."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("no answer")

    client = NvidiaClient(
        api_key=KEY,
        chain=("one", "two"),
        timeout_s=5.0,
        probe_timeout_s=5.0,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(EveryModelTimedOut, match="no model in the chain answered"):
        client.complete([{"role": "user", "content": "hi"}])


def test_the_budget_for_a_turn_can_be_set_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("ACAUTOTUNE_NVIDIA_TIMEOUT_S", "42")
    client = NvidiaClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=_completion())))
    assert client._timeout_s == 42.0


def test_tool_calls_come_back_parsed() -> None:
    """An answer that calls tools is handed to the loop as parsed calls."""
    asked = [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "list_parameters", "arguments": "{}"},
        }
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("tools"):
            assert body["tool_choice"] == "auto"
            assert [tool["function"]["name"] for tool in body["tools"]] == ["list_parameters"]
        asked = [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "list_parameters", "arguments": "{}"},
            }
        ]
        return httpx.Response(200, json=_completion("", asked))

    client = NvidiaClient(api_key=KEY, transport=httpx.MockTransport(handler))
    reply = client.complete(
        [{"role": "user", "content": "what can be changed"}],
        tools=[
            {
                "type": "function",
                "function": {"name": "list_parameters", "parameters": {"type": "object"}},
            }
        ],
    )
    assert reply.tool_calls == (ToolCall(id="call_1", name="list_parameters", arguments={}),)
    assert reply.message["tool_calls"] == asked


def test_arguments_that_are_not_json_are_stated() -> None:
    """A malformed call is the model's own fault and is said so."""

    def handler(request: httpx.Request) -> httpx.Response:
        asked = [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "set_parameter", "arguments": "not json"},
            }
        ]
        return httpx.Response(200, json=_completion("", asked))

    client = NvidiaClient(api_key=KEY, transport=httpx.MockTransport(handler))
    with pytest.raises(LlmError, match="not JSON"):
        client.complete([{"role": "user", "content": "go"}])


def test_the_environment_can_override_the_chain(monkeypatch) -> None:
    monkeypatch.setenv(ENV_MODELS, "one-model, two-model")
    assert chain_from_environment() == ("one-model", "two-model")
    monkeypatch.delenv(ENV_MODELS)
    assert chain_from_environment() == DEFAULT_CHAIN


def test_streaming_sse_yields_tokens_and_tool_calls() -> None:
    """SSE streaming chunks are parsed into tokens and assembled tool calls."""
    sse_body = (
        'data: {"choices": [{"delta": {"content": "Hello "}}]}\n\n'
        'data: {"choices": [{"delta": {"content": "world!"}}]}\n\n'
        'data: {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_123", "type": "function", "function": {"name": "list_cars", "arguments": "{\\"all\\": "}}]}}]}\n\n'
        'data: {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "true}"}}]}}]}\n\n'
        "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            text=sse_body,
        )

    tokens: list[str] = []
    client = NvidiaClient(api_key=KEY, transport=httpx.MockTransport(handler))
    reply = client.complete(
        [{"role": "user", "content": "hi"}],
        on_chunk=lambda t: tokens.append(t),
    )

    assert tokens == ["Hello ", "world!"]
    assert reply.text == "Hello world!"
    assert len(reply.tool_calls) == 1
    assert reply.tool_calls[0].id == "call_123"
    assert reply.tool_calls[0].name == "list_cars"
    assert reply.tool_calls[0].arguments == {"all": True}


# -- the tunnel ------------------------------------------------------------


class FakeRig:
    """The game stood in for: the four calls answer from what the test holds."""

    def __init__(self, logs: list[Path] | None = None) -> None:
        self.asks: list[tuple[str, float, int]] = []
        self.driven: list[tuple[int, Path | None]] = []
        self.restarts = 0
        self._logs = iter(logs or [])

    def wait(self, timeout_s: float, hint: str = "") -> object:
        return object()

    def restart(self) -> None:
        self.restarts += 1

    def drive(self, laps: int, folder: Path, previous, restart_expected: bool = True):
        log = next(self._logs)
        self.driven.append((laps, previous))
        return DriveReport(laps=list(range(laps)), log=log, connected=True)

    def ask(self, key: str, value: float, request: int) -> dict:
        self.asks.append((key, value, request))
        return {"result": "applied", "request": request}

    def close(self) -> None:
        pass


@pytest.fixture
def z4(tmp_path):
    """The real Z4's declarations, with the documents folder stood in for."""
    from acautotune.ac.cars import read_car
    from acautotune.paths import AcPaths

    spec = read_car(AC_ROOT, "bmw_z4_gt3")
    paths = AcPaths(install_root=AC_ROOT, documents_root=tmp_path)
    return spec, paths


def _toolkit(z4, rig: FakeRig, **kwargs) -> Toolkit:
    spec, paths = z4
    return Toolkit(
        paths=paths,
        car_id="bmw_z4_gt3",
        track_id="magione",
        rig=rig,
        spec=spec,
        **kwargs,
    )


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_list_parameters_reports_the_stored_representation(z4) -> None:
    """What the tunnel offers is the car's own declaration, representations
    included: pressures are physical values, the anti-roll bar is clicks."""
    toolkit = _toolkit(z4, FakeRig())
    out = toolkit.list_parameters()
    keys = {parameter["key"]: parameter for parameter in out["parameters"]}
    pressure = keys["PRESSURE_LF"]
    assert pressure["stored_as"] == "physical_value"
    assert pressure["physical_min"] <= 24.0 <= pressure["physical_max"]
    bar = keys["ARB_FRONT"]
    assert bar["stored_as"] == "click_index"
    assert bar["stored_min"] == 0
    assert bar["stored_max"] >= 1
    assert bar["physical_max"] == pytest.approx(
        bar["physical_min"] + bar["stored_max"] * bar["physical_step"]
    )


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_set_parameter_sends_the_change_through_the_rig(z4) -> None:
    """A legal value travels as a numbered request, like every other change."""
    rig = FakeRig()
    toolkit = _toolkit(z4, rig)
    out = toolkit.set_parameter("PRESSURE_LF", 24.0)
    assert out["changed"] == "PRESSURE_LF"
    assert rig.asks == [("PRESSURE_LF", 24.0, 1)]
    assert out["physical_value"] == 24.0


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_one_change_at_a_time_is_the_gate_not_a_suggestion(z4) -> None:
    """A second change before the stint that measures the first is refused."""
    rig = FakeRig()
    toolkit = _toolkit(z4, rig)
    assert "changed" in toolkit.set_parameter("PRESSURE_LF", 24.0)
    out = toolkit.set_parameter("PRESSURE_LR", 26.0)
    assert "error" in out
    assert "one change at a time" in out["error"]
    assert len(rig.asks) == 1


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_values_outside_the_declaration_are_refused_not_moved(z4) -> None:
    """Rule R2 in the tunnel: illegal stored values come back refused."""
    toolkit = _toolkit(z4, FakeRig())
    out = toolkit.set_parameter("PRESSURE_LF", 999.0)
    assert "error" in out
    assert "not a legal stored value" in out["error"]
    out = toolkit.set_parameter("ARB_FRONT", 4.5)
    assert "error" in out
    assert "whole click" in out["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_a_name_the_car_does_not_declare_is_refused(z4) -> None:
    """Rule R11 in the tunnel: the car's own list is the only list there is."""
    toolkit = _toolkit(z4, FakeRig())
    out = toolkit.set_parameter("TURBO_BOOST", 1.0)
    assert "error" in out
    assert "not an adjustment this car declares" in out["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_a_value_that_is_not_a_number_is_refused(z4) -> None:
    toolkit = _toolkit(z4, FakeRig())
    out = toolkit.set_parameter("PRESSURE_LF", "lots")
    assert "error" in out


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_tyre_compound_changes_are_refused(z4) -> None:
    toolkit = _toolkit(z4, FakeRig())
    out = toolkit.set_parameter("TYRES", 1.0)
    assert "error" in out
    assert "cannot change the tyre compound" in out["error"]

    restored = toolkit.restore("TYRES", 0.0)
    assert "error" in restored
    assert "cannot change the tyre compound" in restored["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
@pytest.mark.parametrize("param", ["ABS", "TC", "TRACTION_CONTROL"])
def test_driver_aid_changes_are_refused(z4, param: str) -> None:
    toolkit = _toolkit(z4, FakeRig())
    out = toolkit.set_parameter(param, 1.0)
    assert "error" in out
    assert "cannot change driver aids" in out["error"]

    restored = toolkit.restore(param, 0.0)
    assert "error" in restored
    assert "cannot change driver aids" in restored["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_fuel_changes_are_refused(z4) -> None:
    toolkit = _toolkit(z4, FakeRig())
    out = toolkit.set_parameter("FUEL", 30.0)
    assert "error" in out
    assert "cannot change fuel level" in out["error"]

    restored = toolkit.restore("FUEL", 20.0)
    assert "error" in restored
    assert "cannot change fuel level" in restored["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_a_refused_game_answer_is_the_models_to_read(z4) -> None:
    """The app in the game saying no comes back to the model, not into a crash."""

    class RefusingRig(FakeRig):
        def ask(self, key: str, value: float, request: int) -> dict:
            super().ask(key, value, request)
            return {"result": "refused", "why": "out of range for the running session"}

    toolkit = _toolkit(z4, RefusingRig())
    out = toolkit.set_parameter("PRESSURE_LF", 24.0)
    assert "error" in out
    assert "refused" in out["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_the_word_that_the_program_is_driving_stays_fresh(z4) -> None:
    """A model that thinks for five minutes is still here.

    The word goes stale after a minute in the app in the game, and the app
    parks the car when it goes stale: measured on this machine on 2026-11-01,
    a stint counted nothing because the gap was the model's thinking and not
    the program's absence. So the word is written again from a thread of the
    tool's own, for as long as the session is held.
    """
    import time

    from acautotune.reference import channel as channel_module

    toolkit = _toolkit(z4, FakeRig())
    toolkit.take_the_session()
    try:
        first = channel_module.DRIVE_FILE.read_text(encoding="utf-8")
        time.sleep(1.5)
        second = channel_module.DRIVE_FILE.read_text(encoding="utf-8")
    finally:
        toolkit.close()
    assert first != second, "the word was not written again"
    assert "active=1" in second


def test_closing_the_toolkit_stops_the_heartbeat(z4) -> None:
    """The thread does not outlive the session it was keeping alive."""
    import time

    from acautotune.reference import channel as channel_module

    toolkit = _toolkit(z4, FakeRig())
    toolkit.take_the_session()
    toolkit.close()
    first = channel_module.DRIVE_FILE.read_text(encoding="utf-8")
    time.sleep(1.5)
    assert channel_module.DRIVE_FILE.read_text(encoding="utf-8") == first


def test_run_stint_needs_a_session_first(z4) -> None:
    toolkit = _toolkit(z4, FakeRig())
    out = toolkit.run_stint()
    assert "error" in out
    assert "launch_session" in out["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_launch_session_refuses_when_game_not_running_and_auto_launch_false(z4, monkeypatch) -> None:
    from acautotune.reference import csp, screen

    monkeypatch.setattr(csp, "public_state", lambda index: None)
    monkeypatch.setattr(screen, "the_game_window", lambda: None)

    toolkit = _toolkit(z4, FakeRig(), auto_launch=False)
    out = toolkit.launch_session()
    assert "error" in out
    assert "the game is not running" in out["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_launch_session_starts_game_when_auto_launch_true(z4, monkeypatch) -> None:
    from acautotune import cli
    from acautotune.reference import csp, screen

    monkeypatch.setattr(csp, "public_state", lambda index: None)
    monkeypatch.setattr(screen, "the_game_window", lambda: None)

    started = []

    def fake_start(paths, args):
        started.append((args.car, args.track))
        return True

    monkeypatch.setattr(cli, "_start_the_game_if_asked", fake_start)

    toolkit = _toolkit(z4, FakeRig(), auto_launch=True)
    out = toolkit.launch_session()
    assert out.get("session") == "open"
    assert out.get("car") == "bmw_z4_gt3"
    assert out.get("track") == "magione"
    assert started == [("bmw_z4_gt3", "magione")]
    toolkit.close()


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_a_short_stint_is_refused(z4) -> None:
    toolkit = _toolkit(z4, FakeRig())
    toolkit._launched = True  # the launch is stood in for, as the rig is
    out = toolkit.run_stint(laps=MIN_STINT_LAPS - 1)
    assert "error" in out


@pytest.mark.skipif(
    not HAS_Z4 or not FULL_LOG.is_file(),
    reason="the recorded log or the game is not on this machine",
)
def test_a_stint_is_measured_and_settles_the_change(z4, tmp_path) -> None:
    """A change, a restart, a stint, and the measurement the run was for.

    The log is a slice of the recorded session, read and diagnosed by the
    real code, so what the tool reports is what the car did.
    """
    from acautotune.telemetry.features import analyse
    from acautotune.telemetry.ingest import read_log

    log = read_log(FULL_LOG)
    laps = analyse(log).valid_laps
    chosen = laps[2:8]
    lines = [",".join(log.columns)]
    for row in range(chosen[0].start_row, chosen[-1].end_row + 1):
        values = log.rows[row]
        lines.append(",".join("" if value is None else repr(value) for value in values))
    stint_log = tmp_path / "ac-20261027-220001.csv"
    stint_log.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    rig = FakeRig(logs=[stint_log])
    toolkit = _toolkit(z4, rig)
    toolkit._launched = True  # the launch is stood in for, as the rig is
    assert "changed" in toolkit.set_parameter("PRESSURE_LF", 24.0)

    out = toolkit.run_stint(laps=6)

    # The session is not started again: the game's own restart request is not
    # taken by the game, so a stint measures the laps it drove instead.
    assert rig.restarts == 0
    assert out["counted_laps"] >= MIN_STINT_LAPS
    assert len(out["lap_times_s"]) == out["counted_laps"]
    assert out["best_lap_s"] is not None
    assert out["change_measured"]["key"] == "PRESSURE_LF"
    # The change is settled: the next one is not refused.
    assert "changed" in toolkit.set_parameter("PRESSURE_RF", 24.0)


# -- the web tools ----------------------------------------------------------


def _web_toolkit(handler, z4) -> Toolkit:
    return _toolkit(
        z4,
        FakeRig(),
        http=httpx.Client(transport=httpx.MockTransport(handler), timeout=5.0),
    )


_DDG_PAGE = """
<html><body>
<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fsetup-guide">The <b>setup</b> guide</a>
<a class="result__snippet" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fsetup-guide">How springs and dampers interact.</a>
<a rel="nofollow" class="result__a" href="https://another.example/article">Second article</a>
</body></html>
"""


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_web_search_parses_results(z4) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["q"] == "assetto corsa bump stop setup"
        return httpx.Response(200, text=_DDG_PAGE)

    toolkit = _web_toolkit(handler, z4)
    out = toolkit.web_search("assetto corsa bump stop setup")
    assert out["results"][0] == {
        "title": "The setup guide",
        "url": "https://example.com/setup-guide",
        "snippet": "How springs and dampers interact.",
    }
    assert out["results"][1]["url"] == "https://another.example/article"


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_web_search_failure_comes_back_said(z4) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="busy")

    toolkit = _web_toolkit(handler, z4)
    out = toolkit.web_search("anything")
    assert "error" in out


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_web_fetch_strips_html_to_text(z4) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        page = "<html><head><style>.x{}</style></head><body><script>evil()</script><p>Hello <b>world</b></p></body></html>"
        return httpx.Response(200, headers={"content-type": "text/html"}, text=page)

    toolkit = _web_toolkit(handler, z4)
    out = toolkit.web_fetch("https://example.com/page")
    assert out["text"] == "Hello world"


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_web_fetch_refuses_what_is_not_a_web_page(z4) -> None:
    toolkit = _web_toolkit(
        lambda request: httpx.Response(200, text=""), z4
    )
    out = toolkit.web_fetch("file:///C:/secret.txt")
    assert "error" in out
    assert "http" in out["error"]


# -- the loop ---------------------------------------------------------------


class ScriptedClient:
    """The model stood in for: answers with the replies it was given."""

    def __init__(self, replies: list) -> None:
        self.replies = list(replies)
        self.tool_lists: list[list] = []

    def complete(self, messages, tools=None, on_chunk=None):
        self.tool_lists.append(tools)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if on_chunk is not None and getattr(reply, "text", ""):
            on_chunk(reply.text)
        return reply


def _call(name: str, arguments: dict, call_id: str = "call_1") -> ChatReply:
    raw = [
        {
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }
    ]
    return ChatReply(
        model="scripted",
        message={"role": "assistant", "content": "", "tool_calls": raw},
        text="",
        tool_calls=(ToolCall(id=call_id, name=name, arguments=arguments),),
    )


def _final(text: str) -> ChatReply:
    return ChatReply(
        model="scripted",
        message={"role": "assistant", "content": text},
        text=text,
    )


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_the_loop_runs_tools_until_the_report(z4, tmp_path) -> None:
    """Tool calls execute through the real tunnel; the report ends the run."""
    toolkit = _toolkit(z4, FakeRig())
    client = ScriptedClient(
        [
            _call("list_parameters", {}),
            _call("set_parameter", {"key": "PRESSURE_LF", "value": 24.0}),
            _final("the report: pressures equalised, next the springs"),
        ]
    )
    transcript = tmp_path / "agent.json"
    steps: list[Step] = []

    report = run("tune the car", toolkit, client, transcript, on_step=steps.append)

    assert report == "the report: pressures equalised, next the springs"
    assert [step.call.name for step in steps] == ["list_parameters", "set_parameter"]
    assert "changed" in steps[1].result
    # The tools the model was offered are the tunnel's own schemas.
    assert client.tool_lists[0] == toolkit.schemas()
    # The conversation is on disk where a stopped run can still be read.
    record = json.loads(transcript.read_text(encoding="utf-8"))
    assert record["partial"] is False
    roles = [message["role"] for message in record["messages"]]
    assert roles.count("tool") == 2


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_a_call_to_a_tool_that_does_not_exist_comes_back_said(z4, tmp_path) -> None:
    """The tunnel's answer to a reach outside it is read by the model."""
    toolkit = _toolkit(z4, FakeRig())
    client = ScriptedClient(
        [
            _call("delete_everything", {}),
            _final("understood, I stay inside the tools"),
        ]
    )
    steps: list[Step] = []
    report = run("tune the car", toolkit, client, None, on_step=steps.append)

    assert report == "understood, I stay inside the tools"
    assert "no tool named" in steps[0].result["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_a_run_that_never_ends_is_stopped(z4, tmp_path) -> None:
    """The bound is the backstop: no report, no deliverable, the run stops."""
    toolkit = _toolkit(z4, FakeRig())
    client = ScriptedClient([_call("list_parameters", {})] * 3)
    transcript = tmp_path / "agent.json"

    with pytest.raises(AgentError, match="did not finish"):
        run("tune the car", toolkit, client, transcript, max_steps=3)

    record = json.loads(transcript.read_text(encoding="utf-8"))
    assert record["partial"] is True


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_a_timed_out_chain_stops_the_run(z4, tmp_path) -> None:
    from acautotune.agent.client import EveryModelTimedOut

    toolkit = _toolkit(z4, FakeRig())
    client = ScriptedClient([EveryModelTimedOut("every model timed out")])
    with pytest.raises(EveryModelTimedOut):
        run("tune the car", toolkit, client, tmp_path / "agent.json")


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_a_parameter_stored_in_a_finer_unit_is_adopted_in_list_and_set(
    z4, monkeypatch
) -> None:
    """Camber stored in tenths of a degree (`-27`) is listed and set in tenths (`ADR-0064`)."""
    from acautotune.ac.setups import SetupValues, write_setup
    from acautotune.reference import channel as channel_module

    spec, paths = z4
    monkeypatch.setattr(channel_module, "the_current_setup_for", lambda car_id: None)
    last = paths.setups_root / "bmw_z4_gt3" / "generic" / "last.ini"
    last.parent.mkdir(parents=True, exist_ok=True)
    write_setup(
        last,
        SetupValues(
            values={
                "CAMBER_LF": -27.0,
                "CAMBER_RF": -27.0,
                "CAMBER_LR": -13.0,
                "CAMBER_RR": -13.0,
            }
        ),
    )
    toolkit = _toolkit(z4, FakeRig())

    by_key = {item["key"]: item for item in toolkit.list_parameters()["parameters"]}
    assert by_key["CAMBER_LF"]["stored_min"] == pytest.approx(-50.0)
    assert by_key["CAMBER_LF"]["stored_max"] == pytest.approx(-5.0)
    assert by_key["CAMBER_LF"]["stored_scale"] == pytest.approx(0.1)

    changed = toolkit.set_parameter("CAMBER_LF", -28)
    assert changed["changed"] == "CAMBER_LF"
    assert changed["before"] == pytest.approx(-27.0)
    assert changed["stored_value"] == pytest.approx(-28.0)
    assert changed["physical_value"] == pytest.approx(-2.8)

    restored = toolkit.restore("CAMBER_LF", -27.0)
    assert restored["restored"] == "CAMBER_LF"
    assert restored["stored_value"] == pytest.approx(-27.0)


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_toolkit_cross_car_and_track_reading_and_restriction(z4) -> None:
    toolkit = _toolkit(z4, FakeRig())
    cars = toolkit.list_cars()
    assert "cars" in cars
    car_ids = [c["id"] for c in cars["cars"]]
    assert "bmw_z4_gt3" in car_ids

    tracks = toolkit.list_tracks()
    assert "tracks" in tracks
    track_ids = [t["id"] for t in tracks["tracks"]]
    assert "magione" in track_ids

    setups = toolkit.list_setups(car="bmw_z4_gt3", track="magione")
    assert "profiles" in setups
    assert setups["car"] == "bmw_z4_gt3"

    other_car = "cadillac_ct5v_blackwing_c"
    if other_car in car_ids:
        params = toolkit.list_parameters(car=other_car)
        assert "parameters" in params
        keys = [p["key"] for p in params["parameters"]]
        assert "PRESSURE_LF" in keys

        setup = toolkit.get_current_setup(car=other_car)
        assert "values" in setup

    launch_err_car = toolkit.launch_session(car="ferrari_458")
    assert "error" in launch_err_car
    assert "restricted" in launch_err_car["error"]

    launch_err_track = toolkit.launch_session(track="monza")
    assert "error" in launch_err_track
    assert "restricted" in launch_err_track["error"]

    toolkit._launched = True
    stint_err_car = toolkit.run_stint(laps=MIN_STINT_LAPS, car="ferrari_458")
    assert "error" in stint_err_car
    assert "restricted" in stint_err_car["error"]

    stint_err_track = toolkit.run_stint(laps=MIN_STINT_LAPS, track="monza")
    assert "error" in stint_err_track
    assert "restricted" in stint_err_track["error"]

    set_err = toolkit.set_parameter("PRESSURE_LF", 24.0, car="ferrari_458")
    assert "error" in set_err
    assert "live game adjustments only apply to the active car" in set_err["error"]

    restore_err = toolkit.restore("PRESSURE_LF", 24.0, car="ferrari_458")
    assert "error" in restore_err
    assert "live game adjustments only apply to the active car" in restore_err["error"]


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_conversation_prompt_identifies_active_car_and_track(z4) -> None:
    from acautotune.agent.conversation import Conversation

    toolkit = _toolkit(z4, FakeRig())
    client = ScriptedClient([_final("hello driver")])
    conv = Conversation(toolkit, client)

    system_msg = conv._messages[0]["content"]
    assert "CURRENT ACTIVE SESSION:" in system_msg
    assert "bmw_z4_gt3" in system_msg
    assert "magione" in system_msg
    assert "Current Setup" in system_msg
    assert "PRESSURE_LF" in system_msg


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_toolkit_list_cars_and_tracks(z4) -> None:
    toolkit = _toolkit(z4, FakeRig())
    data = toolkit.list_cars_and_tracks()
    assert "active_car" in data
    assert data["active_car"]["id"] == "bmw_z4_gt3"
    assert "active_track" in data
    assert data["active_track"]["id"] == "magione"
    assert len(data["cars"]) > 0
    assert len(data["tracks"]) > 0


@pytest.mark.skipif(not HAS_Z4, reason="the game is not on this machine")
def test_toolkit_get_setup_for_car_and_track_with_optimal_detection(z4) -> None:
    from acautotune.ac.setups import SetupValues, write_setup

    spec, paths = z4
    toolkit = _toolkit(z4, FakeRig())

    # Create dummy autotune-result.ini for z4 on magione
    track_dir = paths.setups_root / "bmw_z4_gt3" / "magione"
    track_dir.mkdir(parents=True, exist_ok=True)
    opt_file = track_dir / "autotune-result.ini"
    write_setup(opt_file, SetupValues(values={"PRESSURE_LF": 25.5, "ARB_FRONT": 3.0}))

    # Query using human names and check optimal detection
    res = toolkit.get_setup_for_car_and_track(
        car="BMW Z4 GT3",
        track="magione",
        profile="autotune-result.ini",
    )
    assert res["car"] == "bmw_z4_gt3"
    assert res["track"] == "magione"
    assert res["is_optimal_setup"] is True
    assert res["optimal_setup_available"] is True
    assert res["values"]["PRESSURE_LF"] == 25.5

    # Query default setup of another car without autotune-result
    res2 = toolkit.get_setup_for_car_and_track(
        car="bmw_z4_gt3",
        track="magione",
        profile="non_existent.ini",
    )
    assert "error" in res2



