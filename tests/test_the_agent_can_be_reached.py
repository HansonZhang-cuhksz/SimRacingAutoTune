"""The two doors the agent is reached by, and how they are wired.

What is stood in for here: the model (nothing in these tests calls one) and
the work itself (the worker is watched rather than run, because running it
would start the game). What is real: the argument parser's shape, the route
that decides which kind of conversation a message belongs to, and the tunnel
the worker would hand the conversation.

The ends of the agent are tested where they are built: the chain and the
tunnel in `test_agent.py`, the automatic run and the conversation in
`test_agent_autotune.py`.
"""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

from acautotune import cli
from acautotune.web import server, worker
from acautotune.web.state import PageState

AC_ROOT = Path(r"C:\SteamLibrary\steamapps\common\assettocorsa")

pytestmark = pytest.mark.skipif(
    not (AC_ROOT / "content" / "cars" / "bmw_z4_gt3").is_dir(),
    reason="the game is not on this machine",
)


def test_the_agent_command_needs_only_a_car_and_a_track() -> None:
    """The run the owner asked for: a car, a track, and the stints it drives."""
    parser = cli.build_parser()
    arguments = parser.parse_args(["agent", "--car", "bmw_z4_gt3", "--track", "magione"])
    assert arguments.func is cli.cmd_agent
    assert arguments.stints == 6
    assert arguments.once is False
    assert arguments.laps == 8
    assert arguments.launch is False


def test_the_single_report_flow_is_still_there_when_asked_for() -> None:
    parser = cli.build_parser()
    arguments = parser.parse_args(
        ["agent", "--car", "bmw_z4_gt3", "--track", "magione", "--once", "--stints", "3"]
    )
    assert arguments.once is True
    assert arguments.stints == 3


def test_the_conversation_can_be_the_agent() -> None:
    """`chat --agent` is the agent, and needs no session file of its own."""
    parser = cli.build_parser()
    arguments = parser.parse_args(
        ["chat", "--agent", "--car", "bmw_z4_gt3", "--at", "magione"]
    )
    assert arguments.func is cli.cmd_chat
    assert arguments.agent is True
    assert arguments.file == ""


def test_the_assistant_still_needs_its_session(capsys) -> None:
    """Without --agent the conversation is about a session, and says so."""
    parser = cli.build_parser()
    arguments = parser.parse_args(["chat", "--car", "bmw_z4_gt3"])
    code = cli.cmd_chat(arguments)
    assert code == 2
    assert "--file" in capsys.readouterr().out


# -- the page's route -------------------------------------------------------


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A live server on an ephemeral port, with the game's own data."""
    state = PageState()
    handler = type("Handler", (server._Handler,), {"state": state, "candidates": []})
    httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def _post(client, path, payload):
    conn = HTTPConnection("127.0.0.1", client.server_port)
    conn.request(
        "POST",
        path,
        body=json.dumps(payload),
        headers={"Content-Type": "application/json"},
    )
    response = conn.getresponse()
    body = json.loads(response.read())
    conn.close()
    return response.status, body


def test_the_page_sends_an_agent_message_to_the_agent(
    client, monkeypatch
) -> None:
    """Agent mode on the page reaches the agent's conversation, not the assistant.

    Stood in for: the worker's own work, which would start the game. What
    the route is asked for is what it passes on.
    """
    seen: list[tuple] = []

    def fake_agent(state, paths, car, track, message):
        seen.append((car, track, message))

    def fake_chat(*args, **kwargs):
        raise AssertionError("a message in agent mode is not the assistant's")

    monkeypatch.setattr(worker, "start_agent_chat", fake_agent)
    monkeypatch.setattr(worker, "start_chat", fake_chat)

    status, body = _post(
        client,
        "/api/chat",
        {
            "message": "make it turn in better",
            "car": "bmw_z4_gt3",
            "track": "magione",
            "agent": True,
        },
    )

    assert status == 200 and body == {"started": True}
    assert seen == [("bmw_z4_gt3", "magione", "make it turn in better")]


def test_agent_mode_needs_a_car_and_a_track(client) -> None:
    """The agent acts on one car on one track, so it asks for both."""
    status, body = _post(client, "/api/chat", {"message": "hello", "agent": True})
    assert status == 400
    assert "car and a track" in body["error"]
