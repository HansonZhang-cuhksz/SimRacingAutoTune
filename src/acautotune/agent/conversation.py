from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Mapping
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

def make_conversation_prompt(
    car_name: str = "",
    car_id: str = "",
    track_name: str = "",
    track_id: str = "",
    layout_id: str = "",
    current_setup: Mapping[str, Any] | None = None,
) -> str:
    """The system prompt for an agent conversation, identifying active car, track, and setup."""
    session_lines: list[str] = []
    if car_name or car_id:
        c_label = f"{car_name} (id: {car_id})" if car_name and car_id and car_name != car_id else (car_name or car_id)
        session_lines.append(f"- Active Car: {c_label}")
    if track_name or track_id:
        t_label = f"{track_name} (id: {track_id})" if track_name and track_id and track_name != track_id else (track_name or track_id)
        if layout_id:
            t_label += f", layout: {layout_id}"
        session_lines.append(f"- Active Track: {t_label}")

    if current_setup:
        if isinstance(current_setup, Mapping) and "values" in current_setup:
            setup_vals = current_setup.get("values", {})
            src = current_setup.get("source", "")
            is_opt = current_setup.get("is_optimal_setup")
            opt_tag = " [PROGRAM OPTIMAL SETUP]" if is_opt else ""
            src_str = f" ({src}{opt_tag})" if src else (f" ({opt_tag.strip()})" if opt_tag else "")
        elif isinstance(current_setup, Mapping):
            setup_vals = current_setup
            src_str = ""
        else:
            setup_vals = {}
            src_str = ""

        if setup_vals and isinstance(setup_vals, Mapping):
            session_lines.append(f"- Current Setup{src_str}:")
            for k in sorted(setup_vals.keys()):
                v = setup_vals[k]
                val_str = f"{v:g}" if isinstance(v, (int, float)) else str(v)
                session_lines.append(f"  * {k}: {val_str}")

    session_info = "\n\nCURRENT ACTIVE SESSION:\n" + "\n".join(session_lines) if session_lines else ""

    return (
        SYSTEM
        + session_info
        + "\n\nThe driver is in this conversation with you. Answer what he asks "
        "in plain words, say what you did and what came of it when you act, and "
        "never ask him to drive: the stints are driven by the program, not by him.\n"
        "You are aware of the active car, track, and current setup above. You can also inspect configs, "
        "parameters, and setups of other cars or tracks using list_cars_and_tracks, "
        "list_parameters, and get_setup_for_car_and_track to compare chassis configurations or reference setups, "
        "and check if a setup is the program-obtained optimal setup (`autotune-result.ini`). "
        "However, live game test sessions (launch_session, run_stint) and live parameter adjustments "
        "(set_parameter, restore) are strictly restricted to your active car and track."
    )


#: The default extra word the system prompt gets for a conversation.
CONVERSATION = make_conversation_prompt()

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
        self._prompt = self._build_prompt()
        self._messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._prompt}
        ]
        if self._transcript is not None and self._transcript.is_file():
            try:
                data = json.loads(self._transcript.read_text(encoding="utf-8"))
                saved = data.get("messages")
                if isinstance(saved, list) and saved:
                    # Restore previous messages from transcript, keeping updated system prompt
                    restored = [m for m in saved if isinstance(m, dict)]
                    if restored and restored[0].get("role") == "system":
                        self._messages = [{"role": "system", "content": self._prompt}] + restored[1:]
                    else:
                        self._messages = [{"role": "system", "content": self._prompt}] + restored
            except Exception:
                pass

    def _build_prompt(self) -> str:
        car_name = self._toolkit._car_name(self._toolkit.car_id)
        track_name = self._toolkit._track_name(self._toolkit.track_id, self._toolkit.layout_id)
        current_setup = None
        with contextlib.suppress(Exception):
            current_setup = self._toolkit.get_current_setup()
        return make_conversation_prompt(
            car_name=car_name,
            car_id=self._toolkit.car_id,
            track_name=track_name,
            track_id=self._toolkit.track_id,
            layout_id=self._toolkit.layout_id,
            current_setup=current_setup,
        )

    def say(
        self,
        text: str,
        on_step: Callable[[Step], None] | None = None,
        on_chunk: Callable[[str], None] | None = None,
    ) -> str:
        """One driver message, and the model's answer to it.

        Tool calls on the way are executed through the real tunnel and
        reported through `on_step`, so the driver can watch the model work.
        A message the model never answers in words is said to be so, rather
        than left hanging.
        """
        self._prompt = self._build_prompt()
        if self._messages and self._messages[0].get("role") == "system":
            self._messages[0]["content"] = self._prompt
        else:
            self._messages.insert(0, {"role": "system", "content": self._prompt})

        self._messages.append({"role": "user", "content": text})
        for number in range(1, TURNS_PER_MESSAGE + 1):
            reply = drive_turn(self._messages, self._toolkit, self._client, on_step, on_chunk)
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
