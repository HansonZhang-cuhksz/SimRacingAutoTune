from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import httpx

from ..paths import AcPaths
from ..telemetry import bridge
from .client import (
    BASE_URL,
    DEFAULT_CHAIN,
    ENV_API_KEY,
    chain_from_environment,
    http_client,
    key_from_the_machine,
)

# What the run needs before it spends an hour.
#
# A run that is going to fail should fail in the first ten seconds, and say
# what is missing and where it is. Every failure this machine has produced in
# a live run so far was outside the code: no model that answered, a bridge
# build the tool was not written against, a car whose setup could not be
# read. So those four are checked against the machine and the endpoint, and
# each one is reported with its location and what makes it pass.
#
# What is not checked here, because only a session can answer it: whether the
# game is up and the session for this car and track is the one that opened.
# The run itself says that when it takes the session.

#: The shortest string that is a key rather than a placeholder.
MIN_KEY_LENGTH = 20


@dataclass(frozen=True)
class Finding:
    """One thing the run needs, and what the machine says about it."""

    what: str
    ok: bool
    detail: str
    where: str = ""


def check(paths: AcPaths, car_id: str, client: httpx.Client | None = None) -> list[Finding]:
    """Check the run's four prerequisites, in the order a run meets them.

    `client` is where a test stands in for the network; the rest of the check
    reads the machine itself.
    """
    return [
        _key(),
        _endpoint(client),
        _bridge(paths),
        _setup(paths, car_id),
    ]


def _key() -> Finding:
    key = key_from_the_machine()
    if not key:
        return Finding(
            what="the NVIDIA key",
            ok=False,
            detail=f"{ENV_API_KEY} is not set in this shell",
            where=f"set it with: $env:{ENV_API_KEY} = \"<your key>\"",
        )
    if len(key) < MIN_KEY_LENGTH:
        return Finding(
            what="the NVIDIA key",
            ok=False,
            detail=f"{ENV_API_KEY} is set but is {len(key)} characters, which is a "
            f"placeholder rather than a key of the {MIN_KEY_LENGTH} or more a key has",
            where="copy the key from build.nvidia.com",
        )
    return Finding(what="the NVIDIA key", ok=True, detail=f"{ENV_API_KEY} is set")


def _endpoint(client: httpx.Client | None) -> Finding:
    """Whether the endpoint answers, and whether the chain's models are on it.

    The model list is read rather than a completion being made: it proves the
    key and the network without spending a token, and it is the only way to
    learn that one of the four models has been renamed before the run starts
    sliding down the chain for a reason nobody can see.
    """
    key = key_from_the_machine()
    if not key:
        # Without a key there is nothing to ask the endpoint, and a request
        # with an empty half is not a reachability test: it would report the
        # header as the fault and send the owner to the network for nothing.
        return Finding(
            what="the NVIDIA endpoint",
            ok=False,
            detail=f"not checked, because {ENV_API_KEY} is not set",
            where="set the key, then run this check again",
        )
    owner = client is None
    http = client or http_client(base_url=BASE_URL, timeout=20.0)
    try:
        response = http.get(
            "/models", headers={"Authorization": f"Bearer {key}"}
        )
    except httpx.HTTPError as error:
        return Finding(
            what="the NVIDIA endpoint",
            ok=False,
            detail=f"{BASE_URL} could not be reached: {error}",
            where="check the network or any proxy setting",
        )
    finally:
        if owner:
            http.close()
    if response.status_code >= 400:
        return Finding(
            what="the NVIDIA endpoint",
            ok=False,
            detail=f"{BASE_URL} answered {response.status_code}: {response.text[:200]}",
            where="a refused key is a 401; anything else is the endpoint's own state",
        )
    try:
        listed = {
            str(model.get("id"))
            for model in response.json().get("data", [])
            if isinstance(model, dict)
        }
    except (ValueError, AttributeError):
        return Finding(
            what="the NVIDIA endpoint",
            ok=False,
            detail="the endpoint answered with something that is not a model list",
        )
    missing = [model for model in chain_from_environment(DEFAULT_CHAIN) if model not in listed]
    if missing:
        return Finding(
            what="the NVIDIA endpoint",
            ok=False,
            detail=f"reachable, but the chain names models it does not list: "
            f"{', '.join(missing)}",
            where=f"set ACAUTOTUNE_NVIDIA_MODELS to names from {BASE_URL}/models",
        )
    return Finding(
        what="the NVIDIA endpoint",
        ok=True,
        detail=f"reachable, and the chain's {len(chain_from_environment(DEFAULT_CHAIN))} "
        "models are all listed",
    )


def _bridge(paths: AcPaths) -> Finding:
    state = bridge.state(paths.install_root)
    if state.path is None:
        return Finding(
            what="the telemetry bridge in the game",
            ok=False,
            detail="the in-game app is not installed, so no stint can be measured",
            where=f"install it to {paths.python_apps_root / 'actelemetry'}",
        )
    if not state.current:
        return Finding(
            what="the telemetry bridge in the game",
            ok=False,
            detail=f"the game has {state.installed} and the tool was written against "
            f"{state.expected}",
            where=f"reinstall the app from the project to {state.path}",
        )
    return Finding(
        what="the telemetry bridge in the game",
        ok=True,
        detail=f"version {state.installed} is installed at {state.path}",
    )


def _setup(paths: AcPaths, car_id: str) -> Finding:
    """Whether the car's setup can be read, which is what the run builds from."""
    from ..ac.setups import last_setup_path, read_setup
    from ..reference import channel

    published = channel.the_current_setup_for(car_id)
    if published:
        return Finding(
            what="the car's setup",
            ok=True,
            detail=f"the running game publishes {len(published)} values for {car_id}",
        )
    path = last_setup_path(paths.setups_root, car_id)
    if path is None:
        return Finding(
            what="the car's setup",
            ok=False,
            detail=f"{car_id} has no saved setup, and the game is not running to "
            "publish the one it has",
            where=f"save a setup for {car_id}, or start the game with the session",
        )
    try:
        values = read_setup(path).values
    except Exception as error:  # the file's own reader decides what a setup is
        return Finding(
            what="the car's setup",
            ok=False,
            detail=f"{path} could not be read: {error}",
            where=str(path),
        )
    return Finding(
        what="the car's setup",
        ok=True,
        detail=f"{len(values)} values read from {Path(path).name}",
        where=str(path),
    )


def describe(findings: list[Finding]) -> str:
    """The findings as the lines a driver reads before starting a run."""
    lines = []
    for finding in findings:
        mark = "ok  " if finding.ok else "MISSING"
        lines.append(f"{mark} {finding.what}: {finding.detail}")
        if not finding.ok and finding.where:
            lines.append(f"       {finding.where}")
    return "\n".join(lines)
