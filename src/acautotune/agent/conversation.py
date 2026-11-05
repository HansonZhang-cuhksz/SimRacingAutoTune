from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .client import NvidiaClient
from .loop import SYSTEM, AgentError, Step, drive_turn, write_transcript
from .tools import Toolkit

# The conversation the driver has with the agent.
#
# The difference from `run` and `autotune` is who drives: here the driver
# does. One of his messages is one turn of the conversation -- the model may
# act through the tunnel on its way to an answer, reading the car, changing
# it, driving a stint -- and then it answers him in words. The conversation
# keeps its history from message to message, because a conversation that
# forgot what it did would keep doing it again.

#: The extra word the system prompt gets for a conversation: the driver is
#: there, watching, and the model owes him plain answers.
CONVERSATION = (
    SYSTEM
    + "\n\nThe driver is in this conversation with you. Answer what he asks "
    "in plain words, say what you did and what came of it when you act, and "
    "never ask him to drive: the stints are driven by the program, not by him.\n"
    "You are also aware of other cars and tracks in the game: you can read their parameters, "
    "setups, and profiles using list_cars, list_tracks, list_parameters, and get_current_setup "
    "to compare chassis setups or reference parameters. However, live game test sessions and "
    "parameter tuning apply strictly to your active car and track."
)

#: How many model turns one driver message may take before the conversation
#: says so: a message that never lands on words has not been answered.
TURNS_PER_MESSAGE = 12


class Conversation:
    """The agent in conversation with the driver, one message at a time."""

    def __init__(
        self,
        toolkit: Toolkit,
        client: NvidiaClient,
        transcript_path: Path | None = None,
    ) -> None:
        self._toolkit = toolkit
        self._client = client
        self._transcript = transcript_path
        self._messages: list[dict[str, Any]] = [
            {"role": "system", "content": CONVERSATION}
        ]
        if self._transcript is not None and self._transcript.is_file():
            try:
                data = json.loads(self._transcript.read_text(encoding="utf-8"))
                saved = data.get("messages")
                if isinstance(saved, list) and saved:
                    # Restore previous messages from transcript, keeping updated system prompt
                    restored = [m for m in saved if isinstance(m, dict)]
                    if restored and restored[0].get("role") == "system":
                        self._messages = [{"role": "system", "content": CONVERSATION}] + restored[1:]
                    else:
                        self._messages = [{"role": "system", "content": CONVERSATION}] + restored
            except Exception:
                pass

    def say(
        self,
        text: str,
        on_step: Callable[[Step], None] | None = None,
    ) -> str:
        """One driver message, and the model's answer to it.

        Tool calls on the way are executed through the real tunnel and
        reported through `on_step`, so the driver can watch the model work.
        A message the model never answers in words is said to be so, rather
        than left hanging.
        """
        self._messages.append({"role": "user", "content": text})
        for number in range(1, TURNS_PER_MESSAGE + 1):
            reply = drive_turn(self._messages, self._toolkit, self._client, on_step)
            if not reply.tool_calls:
                write_transcript(
                    self._transcript, self._messages, model=reply.model, steps=number
                )
                return reply.text
            write_transcript(
                self._transcript,
                self._messages,
                model=reply.model,
                steps=number,
                partial=True,
            )
        raise AgentError(
            f"the model did not answer in {TURNS_PER_MESSAGE} turns; the "
            "conversation is stopped rather than left to spin"
        )
