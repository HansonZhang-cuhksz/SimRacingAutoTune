"""What a run checks about the machine before it spends an hour.

What is stood in for: the network (an httpx transport) and, in one test, each
of the machine's own dependencies. What is real: the readings themselves --
the key in the environment, the bridge build installed in the game, and the
car's saved setup -- and the rule that a missing thing is named with where it
is and what makes it pass.
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from acautotune.agent.client import DEFAULT_CHAIN, ENV_API_KEY
from acautotune.agent.preflight import MIN_KEY_LENGTH, check, describe

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")
HAS_Z4 = (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir()

pytestmark = pytest.mark.skipif(
    not HAS_Z4, reason="the game is not on this machine"
)

KEY = "nvapi-0123456789abcdefghijklmnop"


def _listing(models: tuple[str, ...] = DEFAULT_CHAIN) -> dict:
    return {"data": [{"id": model} for model in models]}


def _client(payload: dict | None = None, status: int = 200) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(status, json=payload if payload is not None else _listing())

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://x/v1")


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """The car with a saved setup, and the bridge the tool expects."""
    from acautotune.paths import AcPaths

    monkeypatch.setenv(ENV_API_KEY, KEY)
    paths = AcPaths(install_root=AC_ROOT, documents_root=tmp_path)
    return paths


def test_a_key_that_is_not_set_is_named_with_how_to_set_it(machine, monkeypatch) -> None:
    # The key is looked for in the environment and in the machine's own
    # settings, so both are taken away rather than assumed to be empty.
    monkeypatch.delenv(ENV_API_KEY, raising=False)
    monkeypatch.setattr("acautotune.agent.preflight.key_from_the_machine", lambda: "")
    findings = check(machine, "bmw_z4_gt3", _client())
    key = findings[0]
    assert key.ok is False
    assert ENV_API_KEY in key.detail
    assert ENV_API_KEY in key.where
    # The endpoint is not blamed for a key that is missing: it was not asked.
    endpoint = findings[1]
    assert endpoint.ok is False
    assert "not checked" in endpoint.detail


def test_a_placeholder_key_is_not_a_key(machine, monkeypatch) -> None:
    monkeypatch.setenv(ENV_API_KEY, "short")
    monkeypatch.setattr("acautotune.agent.preflight.key_from_the_machine", lambda: "short")
    findings = check(machine, "bmw_z4_gt3", _client())
    assert findings[0].ok is False
    assert str(MIN_KEY_LENGTH) in findings[0].detail


def test_a_model_that_has_been_renamed_is_caught_before_the_run(machine) -> None:
    """A chain name the endpoint does not list would look like a timeout live."""
    renamed = tuple("renamed-model" if index == 0 else model
                    for index, model in enumerate(DEFAULT_CHAIN))
    findings = check(machine, "bmw_z4_gt3", _client(_listing(renamed)))
    endpoint = findings[1]
    assert endpoint.ok is False
    # What is named is the model the chain expects and the endpoint no longer
    # lists, because that is the name the owner has to fix.
    assert DEFAULT_CHAIN[0] in endpoint.detail
    assert "ACAUTOTUNE_NVIDIA_MODELS" in endpoint.where


def test_a_refused_key_is_reported_as_the_endpoints_answer(machine) -> None:
    findings = check(machine, "bmw_z4_gt3", _client({"error": "unauthorized"}, status=401))
    assert findings[1].ok is False
    assert "401" in findings[1].detail


def test_an_endpoint_that_cannot_be_reached_is_reported(machine) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://x/v1")
    findings = check(machine, "bmw_z4_gt3", client)
    assert findings[1].ok is False
    assert "could not be reached" in findings[1].detail


def test_the_bridge_installed_in_the_game_is_read_from_the_game(machine) -> None:
    """The check reads the build that is actually installed, not one it assumes."""
    from acautotune.telemetry import bridge

    findings = check(machine, "bmw_z4_gt3", _client())
    finding = next(item for item in findings if "bridge" in item.what)
    state = bridge.state(AC_ROOT)
    if state.path is None:
        assert finding.ok is False
        assert "not installed" in finding.detail
    elif state.current:
        assert finding.ok is True
        assert state.installed in finding.detail
    else:
        assert finding.ok is False
        assert state.installed in finding.detail and state.expected in finding.detail


def test_a_car_with_no_setup_says_so_and_where_one_would_come_from(machine) -> None:
    findings = check(machine, "bmw_z4_gt3", _client())
    setup = next(item for item in findings if "setup" in item.what)
    assert setup.ok is False
    assert "no saved setup" in setup.detail
    assert "start the game" in setup.where


def test_a_saved_setup_is_read_with_its_size(machine) -> None:
    from acautotune.ac.cars import read_car
    from acautotune.ac.setups import SetupValues, write_setup

    spec = read_car(AC_ROOT, "bmw_z4_gt3")
    values = {
        key: (0.0 if spec.parameter(key).stores_click_index else spec.parameter(key).minimum)
        for key in spec.parameter_keys
    }
    write_setup(
        machine.setups_root / "bmw_z4_gt3" / "generic" / "last.ini",
        SetupValues(values=values),
    )
    findings = check(machine, "bmw_z4_gt3", _client())
    setup = next(item for item in findings if "setup" in item.what)
    assert setup.ok is True
    assert str(len(values)) in setup.detail
    assert "last.ini" in setup.where


def test_the_lines_name_each_missing_thing_and_its_way_out() -> None:
    from acautotune.agent.preflight import Finding

    text = describe(
        [
            Finding(what="one", ok=True, detail="there"),
            Finding(what="two", ok=False, detail="gone", where="put it here"),
        ]
    )
    assert "ok   one: there" in text
    assert "MISSING two: gone" in text
    assert "put it here" in text


def test_the_check_route_starts_nothing(machine, monkeypatch, capsys, tmp_path) -> None:
    """`agent --check` reads the machine and returns, without touching the game."""
    from acautotune import cli
    from acautotune.paths import AcPaths

    started: list = []
    monkeypatch.setattr(cli, "_start_the_game_if_asked", lambda *a, **k: started.append(1))
    monkeypatch.setenv(ENV_API_KEY, KEY)
    paths = AcPaths(install_root=AC_ROOT, documents_root=tmp_path)

    class Args:
        car = "bmw_z4_gt3"
        check = True
        launch = True
        track = "magione"

    code = cli._agent_preflight(paths, Args())
    assert code in {0, 1}
    assert started == []
    assert "the NVIDIA key" in capsys.readouterr().out
