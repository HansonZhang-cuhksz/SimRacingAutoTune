"""The state the page and the worker share.

The server answers the page, and the worker runs the things that take time: a
stint, and a model's answer. The two meet here. One lock guards the state,
because the server and the worker are two threads and the state is one thing.

What a stint or a conversation is doing is held as a small record the page
reads while it runs, so the page can show the laps coming in without the
request that started the stint having to wait for it.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field


@dataclass
class RunState:
    """What one run of the optimizer is doing, while it runs."""

    running: bool = False
    car: str = ""
    track: str = ""
    parameter: str = ""
    stage: str = ""
    laps: int = 0
    counted: int = 0
    log: str = ""
    best_s: float | None = None
    certificate: str = ""
    certificate_reason: str = ""
    error: str = ""
    done: bool = False
    thought: str = ""
    step: int = 0
    stop_requested: bool = False


@dataclass
class ChatState:
    """What one exchange with the model is doing, while it runs."""

    thinking: bool = False
    said: list[dict[str, str]] = field(default_factory=list)
    car: str = ""
    track: str = ""


@dataclass
class PageState:
    """Everything the page and the worker share, behind one lock."""

    run: RunState = field(default_factory=RunState)
    chat: ChatState = field(default_factory=ChatState)

    def snapshot(self) -> dict[str, object]:
        """The state as the page reads it, in one consistent view."""
        with _LOCK:
            return {
                "run": {
                    "running": self.run.running,
                    "car": self.run.car,
                    "track": self.run.track,
                    "parameter": self.run.parameter,
                    "stage": self.run.stage,
                    "laps": self.run.laps,
                    "counted": self.run.counted,
                    "log": self.run.log,
                    "best_s": self.run.best_s,
                    "certificate": self.run.certificate,
                    "certificate_reason": self.run.certificate_reason,
                    "error": self.run.error,
                    "done": self.run.done,
                    "thought": self.run.thought,
                    "step": self.run.step,
                    "stop_requested": self.run.stop_requested,
                },
                "chat": {
                    "thinking": self.chat.thinking,
                    "said": list(self.chat.said),
                    "car": self.chat.car,
                    "track": self.chat.track,
                },
            }


_LOCK = threading.Lock()


def locked() -> threading.Lock:
    """The one lock the state is guarded by."""
    return _LOCK
